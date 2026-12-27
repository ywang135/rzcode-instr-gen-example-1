#ifndef HEDIAN_POWER_H_
#define HEDIAN_POWER_H_

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "hedian_config.h"
#include "hedian_queue.h"

typedef enum {
	HEDIAN_STAGE_CC = 0,
	HEDIAN_STAGE_CV = 1,
} hedian_charge_stage_t;

typedef struct {
	char charger_id[HEDIAN_SESSION_ID_MAX_LEN];
	uint32_t rated_kw_x100;
	uint32_t current_kw_x100;
	hedian_charge_stage_t stage;
	bool available;
} hedian_charger_state_t;

typedef struct {
	uint32_t snapshot_version;
	uint32_t transformer_limit_kw_x100;
	uint32_t reserved_kw_x100;
	hedian_charger_state_t chargers[HEDIAN_MAX_CHARGER_COUNT];
	size_t charger_count;
} hedian_capacity_snapshot_t;

typedef struct {
	char charger_id[HEDIAN_SESSION_ID_MAX_LEN];
	char request_id[HEDIAN_SESSION_ID_MAX_LEN];
	uint32_t quota_kw_x100;
	uint32_t score_x1000;
	char reason[HEDIAN_QUEUE_REASON_MAX_LEN];
} hedian_quota_item_t;

typedef struct {
	hedian_quota_item_t items[HEDIAN_MAX_CHARGER_COUNT];
	size_t count;
	uint32_t total_quota_kw_x100;
	uint32_t remaining_kw_x100;
} hedian_quota_result_t;

/* 功率与预算字段单位均为0.01kW，按整数计算以避免浮点累计误差 */
/* 返回0成功，-EINVAL参数非法，-EAGAIN快照过期，输出保证总配额不超可用预算 */
int pa_compute_quota(const hedian_capacity_snapshot_t *snap,
		     const hedian_queue_item_t *queue,
		     size_t n,
		     hedian_quota_result_t *out);

#endif
