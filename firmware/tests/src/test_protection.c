#include <errno.h>
#include <string.h>
#include <zephyr/ztest.h>
#include "hedian_protection.h"

static hedian_session_t start_charging_session(const char *id)
{
	hedian_session_t session;

	zassert_equal(hedian_session_init_at(&session, id, 0U), 0);
	zassert_equal(hedian_session_transition_reason(&session, HEDIAN_SESSION_QUEUED,
						      "排队受理", 1U), 0);
	zassert_equal(hedian_session_transition_reason(&session, HEDIAN_SESSION_CHARGING,
						      "配额下发", 2U), 0);
	return session;
}

static hedian_sample_t normal_sample(void)
{
	hedian_sample_t sample = {
		.current_ma = 10000U,
		.current_limit_ma = 10000U,
		.temp_x10 = 600U,
		.temp_limit_x10 = 1000U,
		.ground_fault = false,
	};
	return sample;
}

ZTEST(protection, test_overcurrent_derates_without_shutdown)
{
	hedian_session_t session = start_charging_session("C07-OC");
	hedian_sample_t sample = normal_sample();
	hedian_protect_event_t event;
	uint32_t quota = 700U;

	/* 1.15倍过流应触发降额而非停机锁定 */
	sample.current_ma = 11500U;
	zassert_equal(prot_evaluate(&sample, &event), 0);
	zassert_equal(event.type, HEDIAN_FAULT_OVERCURRENT);
	zassert_equal(event.action, HEDIAN_PROTECT_DERATE);
	zassert_equal(prot_apply(&session, &event, 3U, &quota), 0);
	zassert_equal(session.state, HEDIAN_SESSION_PAUSED);
	zassert_equal(quota, 490U);
}

ZTEST(protection, test_overtemp_and_ground_shutdown_lock)
{
	hedian_session_t overtemp = start_charging_session("C07-OT");
	hedian_session_t ground = start_charging_session("C07-GD");
	hedian_sample_t sample = normal_sample();
	hedian_protect_event_t event;
	uint32_t quota = 700U;

	sample.temp_x10 = 1050U;
	zassert_equal(prot_evaluate(&sample, &event), 0);
	zassert_equal(event.type, HEDIAN_FAULT_OVERTEMP);
	zassert_equal(event.action, HEDIAN_PROTECT_SHUTDOWN);
	zassert_equal(prot_apply(&overtemp, &event, 3U, &quota), 0);
	zassert_equal(overtemp.state, HEDIAN_SESSION_LOCKED);
	zassert_equal(quota, 0U);
	zassert_equal(hedian_session_transition_reason(&overtemp, HEDIAN_SESSION_CHARGING,
						      "越权启充", 4U), -EPERM);

	sample = normal_sample();
	sample.ground_fault = true;
	zassert_equal(prot_evaluate(&sample, &event), 0);
	zassert_equal(event.type, HEDIAN_FAULT_GROUND);
	zassert_equal(prot_apply(&ground, &event, 3U, &quota), 0);
	zassert_equal(ground.state, HEDIAN_SESSION_LOCKED);
}

ZTEST(protection, test_power_loss_double_buffer_and_safe_resume)
{
	hedian_power_loss_store_t store;
	hedian_capacity_snapshot_t snap;
	hedian_session_t session = start_charging_session("C07-RESUME");
	hedian_sample_t sample = normal_sample();
	hedian_protect_event_t event;
	uint32_t quota = 700U;
	uint32_t restored = 0U;

	sample.current_ma = 11500U;
	zassert_equal(prot_evaluate(&sample, &event), 0);
	zassert_equal(prot_apply(&session, &event, 3U, &quota), 0);
	memset(&store, 0, sizeof(store));
	memset(&snap, 0, sizeof(snap));
	snap.snapshot_version = 1U;
	snap.transformer_limit_kw_x100 = 3000U;
	/* 连续两次写入模拟交替使用双缓冲，活动槽切换后仍可校验通过 */
	zassert_equal(prot_save_context(&store, session.id, quota, HEDIAN_POWER_LOSS_VERSION), 0);
	zassert_equal(prot_save_context(&store, session.id, 490U, HEDIAN_POWER_LOSS_VERSION), 0);
	zassert_equal(prot_restore_context(&store, &snap, &session, &restored), 0);
	zassert_equal(session.state, HEDIAN_SESSION_CHARGING);
	zassert_equal(restored, 490U);

	snap.transformer_limit_kw_x100 = 400U;
	zassert_equal(prot_save_context(&store, session.id, 490U, HEDIAN_POWER_LOSS_VERSION), 0);
	hedian_session_t resumed = start_charging_session("C07-RESUME");
	zassert_equal(hedian_session_transition_reason(&resumed, HEDIAN_SESSION_PAUSED,
						      "过流降额", 3U), 0);
	zassert_equal(prot_restore_context(&store, &snap, &resumed, &restored), 0);
	zassert_equal(restored, 400U);
}

ZTEST(protection, test_corrupted_context_rejects_resume_and_locks)
{
	hedian_power_loss_store_t store;
	hedian_capacity_snapshot_t snap;
	hedian_session_t session = start_charging_session("C07-BAD");
	uint32_t quota = 490U;

	memset(&store, 0, sizeof(store));
	memset(&snap, 0, sizeof(snap));
	snap.snapshot_version = 1U;
	snap.transformer_limit_kw_x100 = 3000U;
	zassert_equal(prot_save_context(&store, session.id, quota, HEDIAN_POWER_LOSS_VERSION), 0);
	store.slots[store.active_slot].crc32 ^= 1U;
	zassert_equal(prot_restore_context(&store, &snap, &session, &quota), -EINVAL);
	zassert_equal(session.state, HEDIAN_SESSION_LOCKED);
}

ZTEST(protection, test_negative_inputs_are_rejected)
{
	hedian_session_t session = start_charging_session("C07-NEG");
	hedian_sample_t sample = normal_sample();
	hedian_protect_event_t event;
	uint32_t quota = 700U;

	/* 非法电量与空标识必须返回-EINVAL且不改变会话状态 */
	zassert_equal(hedian_validate_request_fields("R1", 0U), -EINVAL);
	zassert_equal(hedian_validate_request_fields("R1", 200000U), -EINVAL);
	zassert_equal(hedian_validate_request_fields("", 20000U), -EINVAL);
	zassert_equal(hedian_validate_request_fields(NULL, 20000U), -EINVAL);
	zassert_equal(hedian_validate_request_fields("R1", 20000U), 0);
	zassert_equal(prot_evaluate(NULL, &event), -EINVAL);
	sample.current_limit_ma = 0U;
	zassert_equal(prot_evaluate(&sample, &event), -EINVAL);
	event.type = HEDIAN_FAULT_GROUND;
	event.action = HEDIAN_PROTECT_SHUTDOWN;
	zassert_equal(hedian_session_transition_reason(&session, HEDIAN_SESSION_IDLE,
						      "异常回退", 3U), -EPERM);
	zassert_equal(session.state, HEDIAN_SESSION_CHARGING);
	hedian_session_t idle;
	zassert_equal(hedian_session_init_at(&idle, "C07-IDLE", 0U), 0);
	zassert_equal(prot_apply(&idle, &event, 3U, &quota), -EPERM);
	zassert_equal(idle.state, HEDIAN_SESSION_IDLE);
}

ZTEST_SUITE(protection, NULL, NULL, NULL, NULL, NULL);
