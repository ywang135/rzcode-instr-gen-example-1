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
#if HEDIAN_FEATURE_CLOUD_SYNC
	/* 云端同步开启后由MQTT客户端驱动队列合并与重建，当前默认关闭 */
	hedian_telemetry_queue_t telemetry_queue;

	tel_queue_init(&telemetry_queue);
#endif
	LOG_INF("固件启动完成,会话=%s,状态=%d(%s),队列=%u",
		session.id, session.state, hedian_session_state_name(session.state), queue.count);
	return 0;
}
