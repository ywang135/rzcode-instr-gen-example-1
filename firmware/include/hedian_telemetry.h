#ifndef HEDIAN_TELEMETRY_H_
#define HEDIAN_TELEMETRY_H_

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "hedian_config.h"
#include "hedian_protection.h"

typedef enum {
	HEDIAN_FAULT_LEVEL_LOW = 0,
	HEDIAN_FAULT_LEVEL_MEDIUM,
	HEDIAN_FAULT_LEVEL_HIGH,
} hedian_fault_level_t;

typedef struct {
	hedian_fault_level_t level;
	hedian_fault_type_t type;
} hedian_telemetry_event_t;

typedef struct {
	char device_id[HEDIAN_DEVICE_ID_MAX_LEN + 1];
	char message_id[HEDIAN_MESSAGE_ID_MAX_LEN + 1];
	char firmware_version[HEDIAN_FIRMWARE_VERSION_MAX_LEN + 1];
	uint32_t sequence;
	char site_code[HEDIAN_SITE_CODE_MAX_LEN + 1];
	char session_id[HEDIAN_SESSION_ID_MAX_LEN + 1];
	uint32_t total_power_kw_x100;
	hedian_telemetry_event_t events[HEDIAN_TELEMETRY_EVENT_MAX];
	size_t event_count;
} hedian_telemetry_message_t;

typedef struct {
	hedian_telemetry_message_t items[HEDIAN_TELEMETRY_QUEUE_SIZE];
	size_t head;
	size_t count;
	uint32_t last_sequence;
} hedian_telemetry_queue_t;

/* 编码为云端遥测接口可直接提交的JSON，缓冲区不足返回-E2BIG */
int tel_encode_payload(const hedian_telemetry_message_t *message, char *out, size_t size);
/* 按站点与设备编号拼接发布主题，与云端订阅路径一致 */
int tel_encode_topic(const hedian_telemetry_message_t *message, char *out, size_t size);
/* 枚举值与云端持久化编码的映射，未知值返回NULL */
const char *tel_fault_level_name(hedian_fault_level_t level);
const char *tel_fault_type_name(hedian_fault_type_t type);
/* 校验设备、消息与站点编号，非法返回-EINVAL */
int tel_validate_message(const hedian_telemetry_message_t *message);

void tel_queue_init(hedian_telemetry_queue_t *queue);
/* 断网暂存入环形队列，同一消息ID重复入队返回-EEXIST且不占用新槽位 */
int tel_queue_push(hedian_telemetry_queue_t *queue, const hedian_telemetry_message_t *message);
/* 按入队顺序读取待重放消息，越界返回-EINVAL */
int tel_queue_at(const hedian_telemetry_queue_t *queue, size_t index,
		 hedian_telemetry_message_t *out);
/* 成功发布后从队首移除，返回剩余条数 */
int tel_queue_pop(hedian_telemetry_queue_t *queue);
void tel_queue_clear(hedian_telemetry_queue_t *queue);

#endif
