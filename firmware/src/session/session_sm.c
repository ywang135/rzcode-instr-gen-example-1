#include <errno.h>
#include <string.h>
#include <zephyr/logging/log.h>
#include "hedian_session.h"

LOG_MODULE_REGISTER(hedian_session, CONFIG_LOG_DEFAULT_LEVEL);

int hedian_session_init(hedian_session_t *session, const char *id)
{
	/* 留出一个字节给终止符，避免ID被截断后与云端记录不匹配 */
	if (session == NULL || id == NULL || strlen(id) >= HEDIAN_SESSION_ID_MAX_LEN) {
		return -EINVAL;
	}
	memset(session, 0, sizeof(*session));
	strncpy(session->id, id, sizeof(session->id) - 1);
	session->state = HEDIAN_SESSION_IDLE;
	return 0;
}

int hedian_session_transition(hedian_session_t *session, hedian_session_state_t next)
{
	if (session == NULL) {
		return -EINVAL;
	}
	/* 只接受严格向前迁移，防止越级启充 */
	if (next <= session->state) {
		LOG_WRN("拒绝状态回退或重复:%d->%d", session->state, next);
		return -EPERM;
	}
	LOG_INF("会话状态迁移:%d->%d", session->state, next);
	session->state = next;
	return 0;
}
