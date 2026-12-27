#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>
#include "hedian_session.h"
#include "hedian_queue.h"
#include "hedian_mqtt_client.h"

LOG_MODULE_REGISTER(hedian_main, CONFIG_LOG_DEFAULT_LEVEL);

int main(void)
{
	hedian_session_t session;
	hedian_queue_t queue;
	hedian_telemetry_queue_t telemetry_queue;
	hedian_mqtt_link_t link;

	int rc = hedian_session_init(&session, "INIT-SESSION");
	if (rc != 0) {
		LOG_ERR("会话初始化失败:%d", rc);
		return rc;
	}
	rc = hedian_queue_init(&queue);
	if (rc != 0) {
		LOG_ERR("队列初始化失败:%d", rc);
		return rc;
	}
	/* 仿真入口不连接真实代理，发布通道留空，由现场适配层注入 */
	tel_queue_init(&telemetry_queue);
	mqtt_link_init(&link, NULL, NULL);
	LOG_INF("固件启动完成,会话=%s,状态=%d(%s),队列=%u,遥测待重放=%u,开关=auto:%d,protect:%d,sync:%d",
		session.id, session.state, hedian_session_state_name(session.state), queue.count,
		telemetry_queue.count, HEDIAN_FEATURE_AUTO_DISPATCH, HEDIAN_FEATURE_PROTECTION,
		HEDIAN_FEATURE_CLOUD_SYNC);
	return 0;
}
