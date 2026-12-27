#include <errno.h>
#include <string.h>
#include <zephyr/logging/log.h>
#include "hedian_mqtt_client.h"

LOG_MODULE_REGISTER(hedian_mqtt_client, CONFIG_LOG_DEFAULT_LEVEL);

static int encode(const hedian_telemetry_message_t *message, char *topic, size_t topic_size,
		  char *payload, size_t payload_size)
{
	int rc = tel_encode_topic(message, topic, topic_size);
	if (rc != 0) {
		return rc;
	}
	return tel_encode_payload(message, payload, payload_size);
}

static int do_publish(hedian_mqtt_link_t *link, const hedian_telemetry_message_t *message)
{
	char topic[HEDIAN_TELEMETRY_TOPIC_MAX_LEN];
	char payload[HEDIAN_TELEMETRY_PAYLOAD_MAX_LEN];
	int rc = encode(message, topic, sizeof(topic), payload, sizeof(payload));
	if (rc != 0) {
		LOG_ERR("遥测编码失败,rc=%d", rc);
		return rc;
	}
	if (link->publish == NULL) {
		return -EINVAL;
	}
	rc = link->publish(topic, payload, link->ctx);
	if (rc != 0) {
		/* 发布失败保留原帧，重连后按序列号重放而不是丢弃采样结果 */
		LOG_WRN("遥测发布失败,sequence=%u,rc=%d", message->sequence, rc);
		return rc;
	}
	memcpy(link->last_payload, payload, strlen(payload) + 1);
	link->published_count++;
	link->last_replayed_sequence = message->sequence;
	LOG_INF("遥测发布成功,topic=%s,sequence=%u", topic, message->sequence);
	return 0;
}

void mqtt_link_init(hedian_mqtt_link_t *link, hedian_mqtt_publish_fn publish, void *ctx)
{
	if (link == NULL) {
		return;
	}
	memset(link, 0, sizeof(*link));
	link->publish = publish;
	link->ctx = ctx;
}

int mqtt_link_set_connected(hedian_mqtt_link_t *link, bool connected)
{
	if (link == NULL) {
		return -EINVAL;
	}
	/* 仅在线转离线累计重连次数，重复离线通知不消耗重试额度 */
	if (!connected && link->connected) {
		link->reconnect_attempts++;
		if (link->reconnect_attempts > HEDIAN_MQTT_RECONNECT_MAX) {
			LOG_ERR("MQTT重连次数超限,attempts=%u", link->reconnect_attempts);
			return -ETIMEDOUT;
		}
	}
	link->connected = connected;
	if (connected) {
		LOG_INF("MQTT连接恢复,待重放=%u", (uint32_t)link->pending.count);
	}
	return 0;
}

int mqtt_link_submit(hedian_mqtt_link_t *link, const hedian_telemetry_message_t *message)
{
	if (link == NULL) {
		return -EINVAL;
	}
	int rc = tel_validate_message(message);
	if (rc != 0) {
		return rc;
	}
	/* 有待重放帧时先补发旧帧，避免新帧越过旧序列号先到云端 */
	if (link->connected && link->pending.count == 0) {
		rc = do_publish(link, message);
		if (rc == 0) {
			return 0;
		}
	}
	return tel_queue_push(&link->pending, message);
}

/* 逐条发布成功后再出队，任一条失败时剩余帧保留到下次重连 */
int mqtt_link_replay(hedian_mqtt_link_t *link)
{
	if (link == NULL || !link->connected) {
		return -EINVAL;
	}
	/* 队列已在入队时按sequence递增去重，逐条成功后再出队保证不丢帧 */
	while (link->pending.count > 0) {
		hedian_telemetry_message_t message;
		int rc = tel_queue_at(&link->pending, 0, &message);
		if (rc != 0) {
			return rc;
		}
		rc = do_publish(link, &message);
		if (rc != 0) {
			return rc;
		}
		tel_queue_pop(&link->pending);
		link->replayed_count++;
	}
	return 0;
}

int mqtt_link_rebuild_queue(hedian_queue_t *queue,
			    const hedian_queue_item_t *cloud_items,
			    size_t n,
			    uint32_t now_min,
			    uint32_t timeout_min)
{
	if (queue == NULL) {
		return -EINVAL;
	}
	/* 云端快照补齐本地缺失请求后统一重排，断网前后顺序可核对 */
	int rc = hedian_queue_merge_cloud(queue, cloud_items, n);
	if (rc != 0) {
		return rc;
	}
	rc = hedian_queue_rebuild(queue, now_min, timeout_min);
	if (rc != 0) {
		return rc;
	}
	return (int)queue->count;
}

int mqtt_link_last_payload(const hedian_mqtt_link_t *link, char *out, size_t size)
{
	if (link == NULL || out == NULL || size == 0) {
		return -EINVAL;
	}
	size_t len = strlen(link->last_payload);
	if (len >= size) {
		return -E2BIG;
	}
	memcpy(out, link->last_payload, len + 1);
	return 0;
}
