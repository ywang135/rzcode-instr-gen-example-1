#include <errno.h>
#include <stddef.h>
#include <string.h>
#include <zephyr/logging/log.h>
#include "hedian_protection.h"

LOG_MODULE_REGISTER(hedian_protection, CONFIG_LOG_DEFAULT_LEVEL);

#define CRC32_POLYNOMIAL 0xEDB88320U

static uint32_t crc32_calc(const uint8_t *data, size_t len)
{
	uint32_t crc = 0xFFFFFFFFU;
	for (size_t i = 0; i < len; i++) {
		crc ^= data[i];
		for (int bit = 0; bit < 8; bit++) {
			crc = (crc >> 1) ^ ((crc & 1U) ? CRC32_POLYNOMIAL : 0U);
		}
	}
	return ~crc;
}

static uint32_t record_crc(const hedian_power_loss_record_t *record)
{
	/* 校验范围覆盖除crc32字段外的全部现场内容，防止半写与位翻转 */
	size_t len = offsetof(hedian_power_loss_record_t, crc32);
	return crc32_calc((const uint8_t *)record, len);
}

static void set_event(hedian_protect_event_t *event,
		      hedian_fault_type_t type,
		      hedian_protect_action_t action,
		      const char *detail)
{
	event->type = type;
	event->action = action;
	strncpy(event->detail, detail, sizeof(event->detail) - 1);
}

int prot_evaluate(const hedian_sample_t *sample, hedian_protect_event_t *event)
{
	if (sample == NULL || event == NULL || sample->current_limit_ma == 0U ||
	    sample->temp_limit_x10 == 0U) {
		return -EINVAL;
	}
	memset(event, 0, sizeof(*event));
	/* 接地与过温属高等级，优先于过流判定，避免降额延误停机 */
	if (sample->ground_fault) {
		set_event(event, HEDIAN_FAULT_GROUND, HEDIAN_PROTECT_SHUTDOWN, "接地异常停机锁定");
	} else if (sample->temp_x10 >= sample->temp_limit_x10 *
		   HEDIAN_OVERTEMP_RATIO_PERCENT / HEDIAN_PERCENT_BASE) {
		set_event(event, HEDIAN_FAULT_OVERTEMP, HEDIAN_PROTECT_SHUTDOWN, "过温超限停机锁定");
	} else if (sample->current_ma >= sample->current_limit_ma *
		   HEDIAN_OVERCURRENT_RATIO_PERCENT / HEDIAN_PERCENT_BASE) {
		set_event(event, HEDIAN_FAULT_OVERCURRENT, HEDIAN_PROTECT_DERATE, "过流降功率");
	}
	LOG_INF("保护判定:type=%d,action=%d", event->type, event->action);
	return 0;
}

int prot_apply(hedian_session_t *session,
	       const hedian_protect_event_t *event,
	       uint32_t now_min,
	       uint32_t *quota_kw_x100)
{
	if (session == NULL || event == NULL || quota_kw_x100 == NULL) {
		return -EINVAL;
	}
	if (event->action == HEDIAN_PROTECT_NONE) {
		return 0;
	}
	if (event->action == HEDIAN_PROTECT_DERATE) {
		/* 仅在充电中降额，避免对已停机会话重复扣减配额 */
		if (session->state != HEDIAN_SESSION_CHARGING) {
			LOG_WRN("非充电状态拒绝降额动作:%d", session->state);
			return -EPERM;
		}
		int rc = hedian_session_transition_reason(session, HEDIAN_SESSION_PAUSED,
							 event->detail, now_min);
		if (rc != 0) {
			return rc;
		}
		*quota_kw_x100 = *quota_kw_x100 * HEDIAN_PROTECT_DERATE_PERCENT /
				 HEDIAN_PERCENT_BASE;
		return 0;
	}
	/* 高等级动作先进入保护态再锁定，桩端不再提供越权恢复入口 */
	if (session->state != HEDIAN_SESSION_CHARGING && session->state != HEDIAN_SESSION_PAUSED) {
		LOG_WRN("当前状态拒绝停机锁定:%d", session->state);
		return -EPERM;
	}
	int rc = hedian_session_transition_reason(session, HEDIAN_SESSION_PROTECTED,
						 event->detail, now_min);
	if (rc != 0) {
		return rc;
	}
	rc = hedian_session_transition_reason(session, HEDIAN_SESSION_LOCKED,
					     "高等级保护锁定", now_min);
	if (rc != 0) {
		return rc;
	}
	*quota_kw_x100 = 0U;
	return 0;
}

int prot_save_context(hedian_power_loss_store_t *store,
		      const char *session_id,
		      uint32_t quota_kw_x100,
		      uint32_t version)
{
	if (store == NULL || session_id == NULL || session_id[0] == '\0' ||
	    strlen(session_id) >= HEDIAN_SESSION_ID_MAX_LEN) {
		return -EINVAL;
	}
	uint8_t target = store->active_slot == 0U ? 1U : 0U;
	hedian_power_loss_record_t *record = &store->slots[target];

	memset(record, 0, sizeof(*record));
	strncpy(record->session_id, session_id, sizeof(record->session_id) - 1);
	record->quota_kw_x100 = quota_kw_x100;
	record->version = version;
	record->crc32 = record_crc(record);
	store->active_slot = target;
	LOG_INF("掉电现场已保存:slot=%u,version=%u", target, version);
	return 0;
}

static const hedian_power_loss_record_t *select_valid_record(
	const hedian_power_loss_store_t *store)
{
	for (uint8_t k = 0; k < 2U; k++) {
		uint8_t slot = (store->active_slot + k) % 2U;
		const hedian_power_loss_record_t *record = &store->slots[slot];
		if (record->version == HEDIAN_POWER_LOSS_VERSION &&
		    record->session_id[0] != '\0' &&
		    record->crc32 == record_crc(record)) {
			return record;
		}
	}
	return NULL;
}

int prot_restore_context(hedian_power_loss_store_t *store,
			 const hedian_capacity_snapshot_t *snap,
			 hedian_session_t *session,
			 uint32_t *quota_kw_x100)
{
	if (store == NULL || snap == NULL || session == NULL || quota_kw_x100 == NULL) {
		return -EINVAL;
	}
	const hedian_power_loss_record_t *record = select_valid_record(store);
	if (record == NULL || strcmp(record->session_id, session->id) != 0) {
		/* 现场损坏或会话不匹配时拒绝续充，并转入安全停机 */
		(void)hedian_session_force_lock(session, "掉电现场损坏安全停机", 0U);
		LOG_ERR("掉电现场校验失败,拒绝续充");
		return -EINVAL;
	}
	if (session->state != HEDIAN_SESSION_PAUSED) {
		LOG_WRN("非暂停状态拒绝现场恢复:%d", session->state);
		return -EPERM;
	}
	uint32_t safe_quota = record->quota_kw_x100;
	if (safe_quota > snap->transformer_limit_kw_x100) {
		safe_quota = snap->transformer_limit_kw_x100;
	}
	int rc = hedian_session_transition_reason(session, HEDIAN_SESSION_CHARGING,
						 "掉电现场校验通过安全续充", 0U);
	if (rc != 0) {
		return rc;
	}
	*quota_kw_x100 = safe_quota;
	LOG_INF("掉电恢复续充完成,quota=%u", safe_quota);
	return 0;
}
