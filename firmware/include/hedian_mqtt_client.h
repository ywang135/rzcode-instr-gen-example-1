#ifndef HEDIAN_MQTT_CLIENT_H_
#define HEDIAN_MQTT_CLIENT_H_

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "hedian_config.h"
#include "hedian_queue.h"
#include "hedian_telemetry.h"

/* 发布通道由调用方注入，固件算法与Zephyr MQTT驱动解耦，便于主机仿真验证 */
typedef int (*hedian_mqtt_publish_fn)(const char *topic, const char *payload, void *ctx);

typedef struct {
	bool connected;
	uint32_t reconnect_attempts;
	uint32_t published_count;
	uint32_t replayed_count;
	uint32_t last_replayed_sequence;
	char last_payload[HEDIAN_TELEMETRY_PAYLOAD_MAX_LEN];
	hedian_telemetry_queue_t pending;
	hedian_mqtt_publish_fn publish;
	void *ctx;
} hedian_mqtt_link_t;

void mqtt_link_init(hedian_mqtt_link_t *link, hedian_mqtt_publish_fn publish, void *ctx);
/* 切换连接状态并累计重连次数，超过上限返回-ETIMEDOUT */
int mqtt_link_set_connected(hedian_mqtt_link_t *link, bool connected);
/* 在线且队列为空时直接发布，否则进入本地环形队列等待重放 */
int mqtt_link_submit(hedian_mqtt_link_t *link, const hedian_telemetry_message_t *message);
/* 重连成功后按sequence递增逐条发布，失败时保留剩余帧待下次重试 */
int mqtt_link_replay(hedian_mqtt_link_t *link);
/* 合并云端队列快照后重建本地顺序，返回重排后的请求数 */
int mqtt_link_rebuild_queue(hedian_queue_t *queue,
			    const hedian_queue_item_t *cloud_items,
			    size_t n,
			    uint32_t now_min,
			    uint32_t timeout_min);
/* 返回最近一次编码的JSON供联调脚本核对，缓冲区不足返回-E2BIG */
int mqtt_link_last_payload(const hedian_mqtt_link_t *link, char *out, size_t size);

#endif
