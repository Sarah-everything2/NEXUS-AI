import unittest

from tools import github_tools


class GitHubPublishValidationTests(unittest.TestCase):

    def payload(self, **overrides):
        value = {
            "owner": "Sarah-everything2",
            "repo": "NEXUS-AI",
            "branch": "main",
            "commit_message": "Test reviewed publication",
            "expected_remote_sha": "a" * 40,
            "paths": ["core/agent.py"],
        }
        value.update(overrides)
        return value

    def test_publish_tool_is_registered_separately(self):
        self.assertIn("publish_worktree", github_tools.WRITE_TOOLS)
        self.assertIn("publish_worktree", github_tools.ALLOWED_TOOLS)
        self.assertIn("list_commits", github_tools.READ_ONLY_TOOLS)

    def test_valid_request_is_normalized(self):
        result = github_tools._validate_publish_request(self.payload())
        self.assertEqual(result["branch"], "main")
        self.assertEqual(result["paths"], ["core/agent.py"])

    def test_rejects_parent_path(self):
        with self.assertRaises(ValueError):
            github_tools._validate_publish_request(
                self.payload(paths=["../secrets.txt"])
            )

    def test_rejects_environment_file(self):
        with self.assertRaises(ValueError):
            github_tools._validate_publish_request(
                self.payload(paths=[".env"])
            )

    def test_rejects_private_key(self):
        with self.assertRaises(ValueError):
            github_tools._validate_publish_request(
                self.payload(paths=["config/wallet.pem"])
            )

    def test_rejects_duplicate_paths(self):
        with self.assertRaises(ValueError):
            github_tools._validate_publish_request(
                self.payload(paths=["core/agent.py", "core/agent.py"])
            )

    def test_rejects_invalid_expected_sha(self):
        with self.assertRaises(ValueError):
            github_tools._validate_publish_request(
                self.payload(expected_remote_sha="not-a-commit")
            )

    def test_remote_identity_supports_https_and_ssh(self):
        self.assertEqual(
            github_tools._remote_repository_identity(
                "https://github.com/Sarah-everything2/NEXUS-AI.git"
            ),
            ("Sarah-everything2", "NEXUS-AI")
        )
        self.assertEqual(
            github_tools._remote_repository_identity(
                "git@github.com:Sarah-everything2/NEXUS-AI.git"
            ),
            ("Sarah-everything2", "NEXUS-AI")
        )


if __name__ == "__main__":
    unittest.main()