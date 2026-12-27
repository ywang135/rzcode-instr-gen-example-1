#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <zephyr/logging/log.h>
#include "hedian_power.h"

LOG_MODULE_REGISTER(hedian_power, CONFIG_LOG_DEFAULT_LEVEL);

#define PA_CV_DERATE_PERCENT 70U
#define PA_QUEUE_WEIGHT 100U
#define PA_URGENT_BONUS 500U
#define PA_CC_STAGE_BONUS 200U
#define PA_LOAD_WEIGHT 10U
#define PA_PERCENT_BASE 100U

typedef struct {
	size_t index;
	uint32_t score_x1000;
	uint32_t queue_points;
	uint32_t urgent_points;
	uint32_t stage_points;
	uint32_t load_points;
	uint32_t cap_kw_x100;
	bool eligible;
	bool cv_derated;
} pa_candidate_t;

static uint32_t min_u32(uint32_t a, uint32_t b)
{
	return a < b ? a : b;
}

static void prepare_candidate(const hedian_capacity_snapshot_t *snap,
			      const hedian_queue_item_t *queue,
			      size_t n,
			      size_t index,
			      pa_candidate_t *cand)
{
	const hedian_charger_state_t *charger = &snap->chargers[index];
	const hedian_queue_item_t *req = index < n ? &queue[index] : NULL;

	memset(cand, 0, sizeof(*cand));
	cand->index = index;
	/* 第一层过滤：桩不可用、已满额或无对应排队请求时直接淘汰 */
	if (!charger->available || charger->current_kw_x100 >= charger->rated_kw_x100 ||
	    req == NULL) {
		return;
	}
	cand->eligible = true;
	/* 得分由队列次序、紧急审批、充电阶段与剩余能力占比四项加权构成 */
	cand->queue_points = (uint32_t)(n - index) * PA_QUEUE_WEIGHT;
	cand->urgent_points = req->urgent_approved ? PA_URGENT_BONUS : 0U;
	cand->stage_points = charger->stage == HEDIAN_STAGE_CC ? PA_CC_STAGE_BONUS : 0U;
	cand->load_points = ((charger->rated_kw_x100 - charger->current_kw_x100) * PA_LOAD_WEIGHT) /
			    charger->rated_kw_x100;
	cand->score_x1000 = cand->queue_points + cand->urgent_points +
			    cand->stage_points + cand->load_points;
	if (charger->stage == HEDIAN_STAGE_CV) {
		/* 恒压阶段按固定比例降额，避免大电流持续叠加导致过温 */
		uint32_t cv_limit = charger->rated_kw_x100 * PA_CV_DERATE_PERCENT / PA_PERCENT_BASE;
		cand->cap_kw_x100 = cv_limit > charger->current_kw_x100 ?
				    cv_limit - charger->current_kw_x100 : 0U;
		cand->cv_derated = true;
	} else {
		cand->cap_kw_x100 = charger->rated_kw_x100 - charger->current_kw_x100;
	}
}

static int compare_candidates(const pa_candidate_t *a, const pa_candidate_t *b)
{
	if (a->score_x1000 != b->score_x1000) {
		return a->score_x1000 > b->score_x1000 ? -1 : 1;
	}
	return a->index < b->index ? -1 : 1;
}

static void sort_order(const pa_candidate_t *cands, size_t count, size_t *order)
{
	/* 定长数组使用插入排序，同分时保持原始桩下标顺序，保证结果可复现 */
	for (size_t i = 0; i < count; i++) {
		order[i] = i;
	}
	for (size_t i = 1; i < count; i++) {
		size_t key = order[i];
		size_t j = i;
		while (j > 0 && compare_candidates(&cands[order[j - 1]], &cands[key]) > 0) {
			order[j] = order[j - 1];
			j--;
		}
		order[j] = key;
	}
}

static void format_reason(const pa_candidate_t *cand,
			  uint32_t quota,
			  uint32_t budget,
			  char *reason,
			  size_t size)
{
	if (!cand->eligible) {
		snprintf(reason, size, "过滤:桩不可用或已满额|总分=%u", cand->score_x1000);
		return;
	}
	if (quota == 0U) {
		/* 零配额必须给出可区分的淘汰原因，便于业主核对与运维排障 */
		if (budget == 0U) {
			snprintf(reason, size, "淘汰:容量预算耗尽|总分=%u", cand->score_x1000);
		} else {
			snprintf(reason, size, "淘汰:恒压降额后无余量|总分=%u", cand->score_x1000);
		}
		return;
	}
	/* 理由按固定字段顺序输出，相同输入可逐字段核对 */
	snprintf(reason, size,
		 "过滤通过|序%u|急%u|阶段%s|队列分%u|紧急分%u|阶段分%u|负荷分%u|总分%u|上限%u%s",
		 (unsigned int)cand->index, cand->urgent_points ? 1U : 0U,
		 cand->cv_derated ? "CV" : "CC", cand->queue_points, cand->urgent_points,
		 cand->stage_points, cand->load_points, cand->score_x1000, quota,
		 cand->cv_derated ? "|恒压70%降额" : "");
}

int pa_compute_quota(const hedian_capacity_snapshot_t *snap,
		     const hedian_queue_item_t *queue,
		     size_t n,
		     hedian_quota_result_t *out)
{
	pa_candidate_t cands[HEDIAN_MAX_CHARGER_COUNT];
	size_t order[HEDIAN_MAX_CHARGER_COUNT];
	uint32_t budget;

	if (snap == NULL || queue == NULL || out == NULL || n == 0U ||
	    snap->charger_count == 0U || snap->charger_count > HEDIAN_MAX_CHARGER_COUNT) {
		return -EINVAL;
	}
	if (snap->snapshot_version == 0U) {
		return -EAGAIN;
	}
	memset(out, 0, sizeof(*out));
	budget = snap->transformer_limit_kw_x100 > snap->reserved_kw_x100 ?
		 snap->transformer_limit_kw_x100 - snap->reserved_kw_x100 : 0U;
	for (size_t i = 0; i < snap->charger_count; i++) {
		prepare_candidate(snap, queue, n, i, &cands[i]);
	}
	/* 先按得分排序再贪心扣减预算，高优先级桩优先获得配额 */
	sort_order(cands, snap->charger_count, order);
	for (size_t k = 0; k < snap->charger_count; k++) {
		pa_candidate_t *cand = &cands[order[k]];
		uint32_t quota = cand->eligible ? min_u32(cand->cap_kw_x100, budget) : 0U;
		hedian_quota_item_t *item = &out->items[cand->index];
		const hedian_charger_state_t *charger = &snap->chargers[cand->index];

		budget -= quota;
		out->total_quota_kw_x100 += quota;
		strncpy(item->charger_id, charger->charger_id, sizeof(item->charger_id) - 1);
		if (cand->index < n) {
			strncpy(item->request_id, queue[cand->index].request_id,
				sizeof(item->request_id) - 1);
		}
		item->quota_kw_x100 = quota;
		item->score_x1000 = cand->score_x1000;
		format_reason(cand, quota, budget, item->reason, sizeof(item->reason));
	}
	out->count = snap->charger_count;
	out->remaining_kw_x100 = budget;
	LOG_INF("配额计算完成,version=%u,total=%u,remaining=%u",
		snap->snapshot_version, out->total_quota_kw_x100, out->remaining_kw_x100);
	return 0;
}
