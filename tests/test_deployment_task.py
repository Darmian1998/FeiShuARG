import unittest

from src.application.deployment_task import (
    WORLD_DEPLOYMENT_INTERACTION,
    DeploymentAttemptRegistry,
    build_deployment_pending,
    deployment_failure_text,
    is_timeout_error,
    matches_deployment_pending,
)


class DeploymentTaskTests(unittest.TestCase):
    def test_registry_rejects_duplicate_until_matching_task_finishes(self) -> None:
        registry = DeploymentAttemptRegistry()

        first = registry.begin("ou_test", "draft1")
        duplicate = registry.begin("ou_test", "draft1")
        registry.finish("ou_test", "draft1", "wrong-task")

        self.assertIsNotNone(first)
        self.assertIsNone(duplicate)
        self.assertTrue(registry.is_active("ou_test", "draft1"))

        registry.finish("ou_test", "draft1", first or "")
        self.assertFalse(registry.is_active("ou_test", "draft1"))
        self.assertIsNotNone(registry.begin("ou_test", "draft1"))

    def test_pending_match_requires_exact_draft_and_task(self) -> None:
        payload = build_deployment_pending(
            draft_id="draft1",
            task_id="task1",
            title="测试世界",
        )
        pending = {
            "interaction_type": WORLD_DEPLOYMENT_INTERACTION,
            "payload_json": payload,
        }

        self.assertTrue(
            matches_deployment_pending(
                pending,
                draft_id="draft1",
                task_id="task1",
            )
        )
        self.assertFalse(
            matches_deployment_pending(
                pending,
                draft_id="draft1",
                task_id="another-task",
            )
        )

    def test_timeout_failure_copy_is_safe_and_retryable(self) -> None:
        error = RuntimeError("wrapper")
        error.__cause__ = TimeoutError("Request timed out")

        text = deployment_failure_text(error, stage="compiling")

        self.assertTrue(is_timeout_error(error))
        self.assertIn("连接超时", text)
        self.assertIn("草稿仍然完整保留", text)
        self.assertNotIn("Request timed out", text)

    def test_deployment_stage_failure_does_not_claim_no_resources_exist(self) -> None:
        text = deployment_failure_text(
            RuntimeError("document creation failed"),
            stage="deploying",
        )

        self.assertIn("部署没有完整完成", text)
        self.assertIn("资源记录", text)

    def test_structured_compile_failure_explains_retry_without_blaming_context(self) -> None:
        text = deployment_failure_text(
            RuntimeError("WorldCompilerAgent 结构化输出失败：模型没有提交 GamePlan 工具结果"),
            stage="compiling",
        )

        self.assertIn("没有返回可校验的完整 GamePlan", text)
        self.assertIn("自动执行结构修复重试", text)
        self.assertNotIn("上下文", text)

    def test_usage_limit_failure_has_natural_retry_copy(self) -> None:
        error = RuntimeError("request failed")
        error.__cause__ = RuntimeError("code=SetLimitExceeded")

        text = deployment_failure_text(error, stage="compiling")

        self.assertIn("创作额度当前已经用完", text)
        self.assertIn("草稿和设定都已完整保留", text)
        self.assertNotIn("SetLimitExceeded", text)
        self.assertNotIn("429", text)


if __name__ == "__main__":
    unittest.main()
