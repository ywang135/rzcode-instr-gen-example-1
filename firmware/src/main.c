#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>
#include "hedian_session.h"

LOG_MODULE_REGISTER(hedian_main, CONFIG_LOG_DEFAULT_LEVEL);

int main(void)
{
	/* 骨架阶段仅验证最小会话初始化，业务调度由后续模块接入 */
	hedian_session_t session;
	int rc = hedian_session_init(&session, "INIT-SESSION");

	if (rc != 0) {
		LOG_ERR("会话初始化失败:%d", rc);
		return rc;
	}
	LOG_INF("固件启动完成,会话=%s,状态=%d", session.id, session.state);
	return 0;
}
