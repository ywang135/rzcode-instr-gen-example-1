#ifndef HEDIAN_PROTECTION_H_
#define HEDIAN_PROTECTION_H_

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "hedian_config.h"
#include "hedian_power.h"
#include "hedian_session.h"

typedef enum {
	HEDIAN_FAULT_NONE = 0,
	HEDIAN_FAULT_OVERCURRENT,
	HEDIAN_FAULT_OVERTEMP,
	HEDIAN_FAULT_GROUND,
} hedian_fault_type_t;

typedef enum {
	HEDIAN_PROTECT_NONE = 0,
	HEDIAN_PROTECT_DERATE,
	HEDIAN_PROTECT_SHUTDOWN,
} hedian_protect_action_t;

typedef struct {
	uint32_t current_ma;
	uint32_t current_limit_ma;
	uint32_t temp_x10;
	uint32_t temp_limit_x10;
	bool ground_fault;
} hedian_sample_t;

typedef struct {
	hedian_fault_type_t type;
	hedian_protect_action_t action;
	uint32_t timestamp_min;
	char detail[HEDIAN_QUEUE_REASON_MAX_LEN];
} hedian_protect_event_t;

typedef struct {
	char session_id[HEDIAN_SESSION_ID_MAX_LEN];
	uint32_t quota_kw_x100;
	uint32_t version;
	uint32_t crc32;
} hedian_power_loss_record_t;

typedef struct {
	hedian_power_loss_record_t slots[2];
	uint8_t active_slot;
} hedian_power_loss_store_t;

/* 按采样值分级判定异常，返回值0表示成功，事件action为NONE表示无异常 */
int prot_evaluate(const hedian_sample_t *sample, hedian_protect_event_t *event);
/* 应用保护动作并原地推进会话状态与配额，非法状态返回-EPERM */
int prot_apply(hedian_session_t *session,
	       const hedian_protect_event_t *event,
	       uint32_t now_min,
	       uint32_t *quota_kw_x100);
/* 掉电现场双缓冲写入，先写备用槽再切换活动槽 */
int prot_save_context(hedian_power_loss_store_t *store,
		      const char *session_id,
		      uint32_t quota_kw_x100,
		      uint32_t version);
/* 恢复后校验现场与容量快照，校验失败拒绝续充并安全停机 */
int prot_restore_context(hedian_power_loss_store_t *store,
			 const hedian_capacity_snapshot_t *snap,
			 hedian_session_t *session,
			 uint32_t *quota_kw_x100);

#endif
