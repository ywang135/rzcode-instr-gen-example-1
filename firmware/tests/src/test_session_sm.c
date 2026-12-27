#include <errno.h>
#include <string.h>
#include <zephyr/ztest.h>
#include "hedian_session.h"

ZTEST(session_sm, test_init_and_ordered_transition)
{
	hedian_session_t session;

	zassert_equal(hedian_session_init(&session, "C01-INIT"), 0);
	zassert_equal(session.state, HEDIAN_SESSION_IDLE);
	zassert_equal(hedian_session_transition(&session, HEDIAN_SESSION_QUEUED), 0);
	/* 回退迁移必须被拒绝，防止重复启充 */
	zassert_equal(hedian_session_transition(&session, HEDIAN_SESSION_IDLE), -EPERM);
}

ZTEST(session_sm, test_skip_transition_rejected_and_timeline_recorded)
{
	hedian_session_t session;

	zassert_equal(hedian_session_init_at(&session, "C04-SKIP", 10U), 0);
	/* 待机直接到充电属于越级，状态必须停留在待机 */
	zassert_equal(hedian_session_transition_reason(&session, HEDIAN_SESSION_CHARGING,
						      "越级启充", 11U), -EPERM);
	zassert_equal(session.state, HEDIAN_SESSION_IDLE);
	zassert_equal(session.event_count, 0);

	zassert_equal(hedian_session_transition_reason(&session, HEDIAN_SESSION_QUEUED,
						      "排队受理", 12U), 0);
	zassert_equal(hedian_session_transition_reason(&session, HEDIAN_SESSION_CHARGING,
						      "配额下发", 13U), 0);
	zassert_equal(session.event_count, 2);
	zassert_equal(session.events[0].timestamp_min, 12U);
	zassert_equal(session.events[0].from, HEDIAN_SESSION_IDLE);
	zassert_equal(session.events[0].to, HEDIAN_SESSION_QUEUED);
	zassert_equal(strcmp(session.events[1].reason, "配额下发"), 0);
	zassert_equal(strcmp(hedian_session_state_name(HEDIAN_SESSION_CHARGING), "充电中"), 0);
}

ZTEST_SUITE(session_sm, NULL, NULL, NULL, NULL, NULL);
