#ifndef HEDIAN_SESSION_H_
#define HEDIAN_SESSION_H_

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
	char id[HEDIAN_SESSION_ID_MAX_LEN];
	hedian_session_state_t state;
} hedian_session_t;

/* 初始化后状态为IDLE；id长度不足HEDIAN_SESSION_ID_MAX_LEN，否则返回-EINVAL */
int hedian_session_init(hedian_session_t *session, const char *id);
/* 迁移成功时原地更新状态，越级或回退返回-EPERM且不改变原状态 */
int hedian_session_transition(hedian_session_t *session, hedian_session_state_t next);

#endif
