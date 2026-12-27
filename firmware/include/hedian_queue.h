#ifndef HEDIAN_QUEUE_H_
#define HEDIAN_QUEUE_H_

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "hedian_config.h"

typedef struct {
	char request_id[HEDIAN_SESSION_ID_MAX_LEN];
	uint32_t created_at_min;
	uint32_t cloud_sequence;
	bool urgent_approved;
	char reason[HEDIAN_QUEUE_REASON_MAX_LEN];
} hedian_queue_item_t;

typedef struct {
	hedian_queue_item_t items[HEDIAN_QUEUE_MAX_ITEMS];
	size_t count;
	uint32_t version;
} hedian_queue_t;

int hedian_queue_init(hedian_queue_t *queue);
/* 追加本地请求，超容量返回-ENOMEM，参数非法返回-EINVAL */
int hedian_queue_add(hedian_queue_t *queue, const hedian_queue_item_t *item);
/* 按request_id合并云端序号与审批结果，重复调用不产生重复请求 */
int hedian_queue_merge_cloud(hedian_queue_t *queue,
			     const hedian_queue_item_t *cloud_items,
			     size_t n);
/* 按紧急审批优先、先到先充、超时移队尾的规则原地重排并写入重排原因 */
int hedian_queue_rebuild(hedian_queue_t *queue, uint32_t now_min, uint32_t timeout_min);

#endif
