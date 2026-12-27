#include <errno.h>
#include <string.h>
#include <zephyr/logging/log.h>
#include "hedian_queue.h"

LOG_MODULE_REGISTER(hedian_queue, CONFIG_LOG_DEFAULT_LEVEL);

static bool is_timed_out(const hedian_queue_item_t *item,
			 uint32_t now_min,
			 uint32_t timeout_min)
{
	/* 先比较大小再做差，避免无符号时间戳回绕或下溢 */
	return now_min > item->created_at_min &&
	       (now_min - item->created_at_min) > timeout_min;
}

static int item_rank(const hedian_queue_item_t *item,
		     uint32_t now_min,
		     uint32_t timeout_min)
{
	if (is_timed_out(item, now_min, timeout_min)) {
		return 2;
	}
	return item->urgent_approved ? 0 : 1;
}

static int item_compare(const hedian_queue_item_t *a,
			const hedian_queue_item_t *b,
			uint32_t now_min,
			uint32_t timeout_min)
{
	int ra = item_rank(a, now_min, timeout_min);
	int rb = item_rank(b, now_min, timeout_min);
	if (ra != rb) {
		return ra - rb;
	}
	if (a->created_at_min != b->created_at_min) {
		return a->created_at_min < b->created_at_min ? -1 : 1;
	}
	if (a->cloud_sequence != b->cloud_sequence) {
		return a->cloud_sequence < b->cloud_sequence ? -1 : 1;
	}
	return strcmp(a->request_id, b->request_id);
}

static void write_reason(hedian_queue_item_t *item,
			 uint32_t now_min,
			 uint32_t timeout_min)
{
	if (is_timed_out(item, now_min, timeout_min)) {
		strncpy(item->reason, "超时重排至队尾", sizeof(item->reason) - 1);
	} else if (item->urgent_approved) {
		strncpy(item->reason, "紧急审批插队", sizeof(item->reason) - 1);
	} else {
		item->reason[0] = '\0';
	}
}

int hedian_queue_init(hedian_queue_t *queue)
{
	if (queue == NULL) {
		return -EINVAL;
	}
	memset(queue, 0, sizeof(*queue));
	return 0;
}

int hedian_queue_add(hedian_queue_t *queue, const hedian_queue_item_t *item)
{
	if (queue == NULL || item == NULL || item->request_id[0] == '\0') {
		return -EINVAL;
	}
	if (queue->count >= HEDIAN_QUEUE_MAX_ITEMS) {
		return -ENOMEM;
	}
	for (size_t i = 0; i < queue->count; i++) {
		if (strcmp(queue->items[i].request_id, item->request_id) == 0) {
			return -EEXIST;
		}
	}
	queue->items[queue->count++] = *item;
	queue->version++;
	return 0;
}

int hedian_queue_merge_cloud(hedian_queue_t *queue,
			     const hedian_queue_item_t *cloud_items,
			     size_t n)
{
	if (queue == NULL || (cloud_items == NULL && n > 0)) {
		return -EINVAL;
	}
	for (size_t i = 0; i < n; i++) {
		const hedian_queue_item_t *remote = &cloud_items[i];
		if (remote->request_id[0] == '\0') {
			return -EINVAL;
		}
		size_t found = queue->count;
		for (size_t j = 0; j < queue->count; j++) {
			if (strcmp(queue->items[j].request_id, remote->request_id) == 0) {
				found = j;
				break;
			}
		}
		/* 云端序号与审批状态优先，本地未记录的请求按新项补入，保证断网不丢单 */
		if (found < queue->count) {
			queue->items[found].cloud_sequence = remote->cloud_sequence;
			queue->items[found].urgent_approved = remote->urgent_approved;
		} else {
			int rc = hedian_queue_add(queue, remote);
			if (rc != 0) {
				return rc;
			}
		}
	}
	queue->version++;
	return 0;
}

int hedian_queue_rebuild(hedian_queue_t *queue, uint32_t now_min, uint32_t timeout_min)
{
	if (queue == NULL) {
		return -EINVAL;
	}
	/* 最多16项，插入排序保证同优先级请求的相对顺序稳定且无额外内存开销 */
	for (size_t i = 1; i < queue->count; i++) {
		hedian_queue_item_t key = queue->items[i];
		size_t j = i;
		while (j > 0 && item_compare(&queue->items[j - 1], &key, now_min, timeout_min) > 0) {
			queue->items[j] = queue->items[j - 1];
			j--;
		}
		queue->items[j] = key;
	}
	for (size_t i = 0; i < queue->count; i++) {
		write_reason(&queue->items[i], now_min, timeout_min);
	}
	queue->version++;
	LOG_INF("队列重建完成,count=%u,version=%u", queue->count, queue->version);
	return 0;
}
