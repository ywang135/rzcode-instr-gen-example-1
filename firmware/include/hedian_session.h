#ifndef HEDIAN_SESSION_H_
#define HEDIAN_SESSION_H_

#include <stddef.h>
#include <stdint.h>
#include "hedian_config.h"

typedef enum {
	HEDIAN_SESSION_IDLE = 0,
	HEDIAN_SESSION_QUEUED,
	HEDIAN_SESSION_CHARGING,
	HEDIAN_SESSION_PAUSED,
	HEDIAN_SESSION_PROTECTED,
	HEDIAN_SESSION_LOCKED,
} hedian_session_state_t;

typedef struct {
	uint32_t timestamp_min;
	hedian_session_state_t from;
	hedian_session_state_t to;
	char reason[HEDIAN_QUEUE_REASON_MAX_LEN];
} hedian_session_event_t;

typedef struct {
	char id[HEDIAN_SESSION_ID_MAX_LEN];
	hedian_session_state_t state;
	uint32_t created_at_min;
	hedian_session_event_t events[HEDIAN_SESSION_EVENT_MAX];
	size_t event_count;
} hedian_session_t;

/* 初始化后状态为IDLE；id长度不足HEDIAN_SESSION_ID_MAX_LEN，否则返回-EINVAL */
int hedian_session_init(hedian_session_t *session, const char *id);
/* 以相对分钟时间戳初始化，便于仿真时间线 */
int hedian_session_init_at(hedian_session_t *session, const char *id, uint32_t now_min);
/* 迁移成功时原地更新状态并追加时间线，越级或回退返回-EPERM且不改变原状态 */
int hedian_session_transition(hedian_session_t *session, hedian_session_state_t next);
int hedian_session_transition_reason(hedian_session_t *session,
				     hedian_session_state_t next,
				     const char *reason,
				     uint32_t now_min);
/* 返回桩端显示用的状态名称，未知状态返回"未知" */
const char *hedian_session_state_name(hedian_session_state_t state);
/* 安全停机直接进入锁定并记录事件，供保护模块与现场校验失败时调用 */
int hedian_session_force_lock(hedian_session_t *session, const char *reason, uint32_t now_min);
/* 校验请求编号与目标电量(单位0.001kWh)，非法返回-EINVAL */
int hedian_validate_request_fields(const char *request_id, uint32_t target_kwh_x1000);

#endif
