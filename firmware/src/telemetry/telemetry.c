#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <zephyr/logging/log.h>
#include <zephyr/sys/util.h>
#include "hedian_telemetry.h"

LOG_MODULE_REGISTER(hedian_telemetry, CONFIG_LOG_DEFAULT_LEVEL);

static const char *const level_names[] = {"low", "medium", "high"};
static const char *const type_names[] = {"none", "overcurrent", "overtemp", "ground_fault"};

const char *tel_fault_level_name(hedian_fault_level_t level)
{
	if ((int)level < 0 || (size_t)level >= ARRAY_SIZE(level_names)) {
		return NULL;
	}
	return level_names[level];
}

const char *tel_fault_type_name(hedian_fault_type_t type)
{
	if ((int)type < 0 || (size_t)type >= ARRAY_SIZE(type_names)) {
		return NULL;
	}
	return type_names[type];
}

int tel_validate_message(const hedian_telemetry_message_t *message)
{
	if (message == NULL) {
		return -EINVAL;
	}
	/* 站点与固件版本由设备配置固化，防止上报端伪造跨站数据 */
	if (message->device_id[0] == '\0' || message->message_id[0] == '\0' ||
	    strcmp(message->site_code, HEDIAN_DEFAULT_SITE_CODE) != 0 ||
	    strcmp(message->firmware_version, HEDIAN_FIRMWARE_VERSION) != 0 ||
	    message->event_count > HEDIAN_TELEMETRY_EVENT_MAX) {
		return -EINVAL;
	}
	return 0;
}

static int append_events(const hedian_telemetry_message_t *message, char *out, size_t size,
			 size_t *offset)
{
	size_t used = *offset;
	for (size_t i = 0; i < message->event_count; i++) {
		const char *level = tel_fault_level_name(message->events[i].level);
		const char *type = tel_fault_type_name(message->events[i].type);
		if (level == NULL || type == NULL || type[0] == '\0') {
			return -EINVAL;
		}
		int written = snprintf(out + used, size - used,
				       "%s{\"level\":\"%s\",\"type\":\"%s\"}",
				       i == 0 ? "" : ",", level, type);
		if (written < 0 || (size_t)written >= size - used) {
			return -E2BIG;
		}
		used += (size_t)written;
	}
	*offset = used;
	return 0;
}

int tel_encode_payload(const hedian_telemetry_message_t *message, char *out, size_t size)
{
	int rc = tel_validate_message(message);
	if (rc != 0) {
		return rc;
	}
	if (out == NULL || size == 0) {
		return -EINVAL;
	}
	/* 功率用整数拆成两位小数，避免嵌入式浮点格式化在弱网重放时产生尾差 */
	int written = snprintf(out, size,
			       "{\"device_id\":\"%s\",\"message_id\":\"%s\","
			       "\"firmware_version\":\"%s\",\"sequence\":%u,"
			       "\"site_code\":\"%s\",\"session_id\":\"%s\","
			       "\"total_power_kw\":\"%u.%02u\",\"protection_events\":[",
			       message->device_id, message->message_id, message->firmware_version,
			       message->sequence, message->site_code, message->session_id,
			       message->total_power_kw_x100 / 100U,
			       message->total_power_kw_x100 % 100U);
	if (written < 0 || (size_t)written >= size) {
		return -E2BIG;
	}
	size_t used = (size_t)written;
	rc = append_events(message, out, size, &used);
	if (rc != 0) {
		return rc;
	}
	written = snprintf(out + used, size - used, "]}");
	if (written < 0 || (size_t)written >= size - used) {
		return -E2BIG;
	}
	return 0;
}

/* 主题按站点与设备分段，云端可按站点订阅而不必解析消息体 */
int tel_encode_topic(const hedian_telemetry_message_t *message, char *out, size_t size)
{
	int rc = tel_validate_message(message);
	if (rc != 0) {
		return rc;
	}
	if (out == NULL || size == 0) {
		return -EINVAL;
	}
	int written = snprintf(out, size, "%s/%s/%s", HEDIAN_TELEMETRY_TOPIC_PREFIX,
			       message->site_code, message->device_id);
	if (written < 0 || (size_t)written >= size) {
		return -E2BIG;
	}
	return 0;
}

/* 环形队列以定长数组实现，避免弱网长期积压时触发堆分配 */
void tel_queue_init(hedian_telemetry_queue_t *queue)
{
	if (queue == NULL) {
		return;
	}
	memset(queue, 0, sizeof(*queue));
}

static size_t slot_of(const hedian_telemetry_queue_t *queue, size_t index)
{
	return (queue->head + index) % HEDIAN_TELEMETRY_QUEUE_SIZE;
}

int tel_queue_push(hedian_telemetry_queue_t *queue, const hedian_telemetry_message_t *message)
{
	if (queue == NULL) {
		return -EINVAL;
	}
	int rc = tel_validate_message(message);
	if (rc != 0) {
		return rc;
	}
	/* 断网期间同一帧可能被采样任务重复提交，队列内去重避免重放放大流量 */
	for (size_t i = 0; i < queue->count; i++) {
		if (strcmp(queue->items[slot_of(queue, i)].message_id, message->message_id) == 0) {
			return -EEXIST;
		}
	}
	/* 重连后按递增序列号重放，非递增的新帧直接拒绝以免云端去重后顺序错乱 */
	if (queue->last_sequence > 0U && message->sequence <= queue->last_sequence) {
		LOG_WRN("遥测序列号非递增,last=%u,got=%u", queue->last_sequence,
			message->sequence);
		return -EINVAL;
	}
	if (queue->count == HEDIAN_TELEMETRY_QUEUE_SIZE) {
		LOG_WRN("遥测环形队列已满,count=%u", (uint32_t)queue->count);
		return -ENOMEM;
	}
	size_t slot = slot_of(queue, queue->count);
	queue->items[slot] = *message;
	queue->count++;
	queue->last_sequence = message->sequence;
	return 0;
}

int tel_queue_at(const hedian_telemetry_queue_t *queue, size_t index,
		 hedian_telemetry_message_t *out)
{
	if (queue == NULL || out == NULL || index >= queue->count) {
		return -EINVAL;
	}
	*out = queue->items[slot_of(queue, index)];
	return 0;
}

int tel_queue_pop(hedian_telemetry_queue_t *queue)
{
	if (queue == NULL || queue->count == 0) {
		return -EINVAL;
	}
	/* 队首出队后复位head，保持队列为空时下标从0开始便于现场读取 */
	queue->head = (queue->head + 1) % HEDIAN_TELEMETRY_QUEUE_SIZE;
	queue->count--;
	if (queue->count == 0) {
		queue->head = 0;
	}
	return (int)queue->count;
}

void tel_queue_clear(hedian_telemetry_queue_t *queue)
{
	if (queue == NULL) {
		return;
	}
	memset(queue->items, 0, sizeof(queue->items));
	queue->head = 0;
	queue->count = 0;
	queue->last_sequence = 0;
}
