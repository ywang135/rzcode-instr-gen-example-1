#include <errno.h>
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

ZTEST_SUITE(session_sm, NULL, NULL, NULL, NULL, NULL);
