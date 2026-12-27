#include <errno.h>
#include <stdbool.h>
#include <string.h>
#include <zephyr/logging/log.h>
#include "hedian_session.h"

LOG_MODULE_REGISTER(hedian_session, CONFIG_LOG_DEFAULT_LEVEL);

int hedian_session_init_at(hedian_session_t *session, const char *id, uint32_t now_min)
{
	/* 留出一个字节给终止符，避免ID被截断后与云端记录不匹配 */
	if (session == NULL || id == NULL || strlen(id) >= HEDIAN_SESSION_ID_MAX_LEN) {
		return -EINVAL;
	}
	memset(session, 0, sizeof(*session));
	strncpy(session->id, id, sizeof(session->id) - 1);
	session->state = HEDIAN_SESSION_IDLE;
	session->created_at_min = now_min;
	return 0;
}

int hedian_session_init(hedian_session_t *session, const char *id)
{
	return hedian_session_init_at(session, id, 0U);
}

static bool is_allowed_transition(hedian_session_state_t from, hedian_session_state_t to)
{
	switch (from) {
	case HEDIAN_SESSION_IDLE:
		return to == HEDIAN_SESSION_QUEUED;
	case HEDIAN_SESSION_QUEUED:
		return to == HEDIAN_SESSION_CHARGING;
	case HEDIAN_SESSION_CHARGING:
		return to == HEDIAN_SESSION_PAUSED || to == HEDIAN_SESSION_PROTECTED;
	case HEDIAN_SESSION_PAUSED:
		/* 中等级降额暂停后允许恢复充电，高等级锁定后不提供桩端恢复边 */
		return to == HEDIAN_SESSION_CHARGING || to == HEDIAN_SESSION_PROTECTED ||
		       to == HEDIAN_SESSION_LOCKED;
	case HEDIAN_SESSION_PROTECTED:
		return to == HEDIAN_SESSION_LOCKED;
	default:
		return false;
	}
}

int hedian_session_transition_reason(hedian_session_t *session,
				     hedian_session_state_t next,
				     const char *reason,
				     uint32_t now_min)
{
	if (session == NULL || next > HEDIAN_SESSION_LOCKED) {
		return -EINVAL;
	}
	/* 仅允许显式声明的相邻迁移边，防止待机越级启充与桩端越权恢复 */
	if (!is_allowed_transition(session->state, next)) {
		LOG_WRN("拒绝非法状态迁移:%d->%d", session->state, next);
		return -EPERM;
	}
	/* 时间线写满时保持状态不变，避免留下无证据的状态跃迁 */
	if (session->event_count >= HEDIAN_SESSION_EVENT_MAX) {
		return -ENOMEM;
	}
	hedian_session_event_t *event = &session->events[session->event_count];
	event->timestamp_min = now_min;
	event->from = session->state;
	event->to = next;
	if (reason != NULL) {
		strncpy(event->reason, reason, sizeof(event->reason) - 1);
	}
	session->event_count++;
	LOG_INF("会话状态迁移:%s:%d->%d", session->id, session->state, next);
	session->state = next;
	return 0;
}

int hedian_session_transition(hedian_session_t *session, hedian_session_state_t next)
{
	return hedian_session_transition_reason(session, next, "", 0U);
}

const char *hedian_session_state_name(hedian_session_state_t state)
{
	static const char *const names[] = {
		"待机", "排队中", "充电中", "已暂停", "保护中", "已锁定"
	};
	if ((int)state < 0 || state > HEDIAN_SESSION_LOCKED) {
		return "未知";
	}
	return names[state];
}

int hedian_session_force_lock(hedian_session_t *session, const char *reason, uint32_t now_min)
{
	if (session == NULL) {
		return -EINVAL;
	}
	if (session->state == HEDIAN_SESSION_LOCKED) {
		return 0;
	}
	if (session->event_count >= HEDIAN_SESSION_EVENT_MAX) {
		return -ENOMEM;
	}
	hedian_session_event_t *event = &session->events[session->event_count++];
	event->timestamp_min = now_min;
	event->from = session->state;
	event->to = HEDIAN_SESSION_LOCKED;
	if (reason != NULL) {
		strncpy(event->reason, reason, sizeof(event->reason) - 1);
	}
	session->state = HEDIAN_SESSION_LOCKED;
	LOG_WRN("安全停机锁定:%s", session->id);
	return 0;
}

int hedian_validate_request_fields(const char *request_id, uint32_t target_kwh_x1000)
{
	if (request_id == NULL || request_id[0] == '\0' ||
	    strlen(request_id) >= HEDIAN_SESSION_ID_MAX_LEN) {
		return -EINVAL;
	}
	if (target_kwh_x1000 < HEDIAN_TARGET_KWH_MIN_X1000 ||
	    target_kwh_x1000 > HEDIAN_TARGET_KWH_MAX_X1000) {
		return -EINVAL;
	}
	return 0;
}
