#include <errno.h>
#include <string.h>
#include <zephyr/ztest.h>
#include "hedian_queue.h"

static hedian_queue_item_t make_item(const char *id,
				     uint32_t created_at_min,
				     uint32_t cloud_sequence,
				     bool urgent_approved)
{
	hedian_queue_item_t item;

	memset(&item, 0, sizeof(item));
	strncpy(item.request_id, id, sizeof(item.request_id) - 1);
	item.created_at_min = created_at_min;
	item.cloud_sequence = cloud_sequence;
	item.urgent_approved = urgent_approved;
	return item;
}

ZTEST(hedian_queue, test_rebuild_urgent_then_first_come)
{
	hedian_queue_t queue;
	hedian_queue_item_t r1 = make_item("R1", 0U, 1U, false);
	hedian_queue_item_t r2 = make_item("R2", 1U, 2U, false);
	hedian_queue_item_t r3 = make_item("R3", 2U, 3U, true);

	zassert_equal(hedian_queue_init(&queue), 0);
	zassert_equal(hedian_queue_add(&queue, &r1), 0);
	zassert_equal(hedian_queue_add(&queue, &r2), 0);
	zassert_equal(hedian_queue_add(&queue, &r3), 0);
	zassert_equal(hedian_queue_rebuild(&queue, 5U, HEDIAN_QUEUE_TIMEOUT_MINUTES), 0);
	zassert_equal(queue.count, 3);
	zassert_equal(strcmp(queue.items[0].request_id, "R3"), 0);
	zassert_equal(strcmp(queue.items[1].request_id, "R1"), 0);
	zassert_equal(strcmp(queue.items[2].request_id, "R2"), 0);
	zassert_equal(strcmp(queue.items[0].reason, "紧急审批插队"), 0);
	zassert_equal(queue.items[1].reason[0], '\0');
}

ZTEST(hedian_queue, test_offline_merge_with_cloud_sequence)
{
	hedian_queue_t queue;
	hedian_queue_item_t local[3] = {
		make_item("R1", 0U, 0U, false),
		make_item("R2", 1U, 0U, false),
		make_item("R3", 2U, 0U, false),
	};
	hedian_queue_item_t cloud[3] = {
		make_item("R1", 0U, 101U, false),
		make_item("R2", 1U, 102U, false),
		make_item("R3", 2U, 103U, true),
	};

	zassert_equal(hedian_queue_init(&queue), 0);
	zassert_equal(hedian_queue_merge_cloud(&queue, local, 3), 0);
	/* 断网5分钟后恢复，使用云端序号与审批状态合并重建，不丢单也不重复 */
	zassert_equal(hedian_queue_merge_cloud(&queue, cloud, 3), 0);
	zassert_equal(hedian_queue_merge_cloud(&queue, cloud, 3), 0);
	zassert_equal(queue.count, 3);
	zassert_equal(hedian_queue_rebuild(&queue, 5U, HEDIAN_QUEUE_TIMEOUT_MINUTES), 0);
	zassert_equal(strcmp(queue.items[0].request_id, "R3"), 0);
	zassert_equal(strcmp(queue.items[1].request_id, "R1"), 0);
	zassert_equal(strcmp(queue.items[2].request_id, "R2"), 0);
	zassert_equal(queue.items[0].cloud_sequence, 103U);
	zassert_equal(queue.items[0].urgent_approved, true);
}

ZTEST(hedian_queue, test_timeout_moves_to_tail_with_reason)
{
	hedian_queue_t queue;
	hedian_queue_item_t r1 = make_item("R1", 0U, 1U, false);
	hedian_queue_item_t r2 = make_item("R2", 1U, 2U, false);
	hedian_queue_item_t r3 = make_item("R3", 2U, 3U, true);

	zassert_equal(hedian_queue_init(&queue), 0);
	zassert_equal(hedian_queue_add(&queue, &r1), 0);
	zassert_equal(hedian_queue_add(&queue, &r2), 0);
	zassert_equal(hedian_queue_add(&queue, &r3), 0);
	/* 第31分钟时R1已超过30分钟阈值，R2与R3尚未超时 */
	zassert_equal(hedian_queue_rebuild(&queue, 31U, HEDIAN_QUEUE_TIMEOUT_MINUTES), 0);
	zassert_equal(queue.count, 3);
	zassert_equal(strcmp(queue.items[0].request_id, "R3"), 0);
	zassert_equal(strcmp(queue.items[1].request_id, "R2"), 0);
	zassert_equal(strcmp(queue.items[2].request_id, "R1"), 0);
	zassert_equal(strcmp(queue.items[2].reason, "超时重排至队尾"), 0);
}

ZTEST_SUITE(hedian_queue, NULL, NULL, NULL, NULL, NULL);
