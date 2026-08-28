import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from src.feishu import FeishuGateway


class FeishuDocumentImageTests(unittest.TestCase):
    @staticmethod
    def _successful_response(*, data=None):
        response = Mock()
        response.success.return_value = True
        response.data = data
        return response

    def test_uploaded_image_token_is_written_back_to_docx_block(self) -> None:
        image_block = SimpleNamespace(block_type=27, block_id="image_block_1")
        create_children = Mock(
            return_value=self._successful_response(
                data=SimpleNamespace(children=[image_block])
            )
        )
        upload_all = Mock(
            return_value=self._successful_response(
                data=SimpleNamespace(file_token="box_image_token")
            )
        )
        patch_block = Mock(return_value=self._successful_response())
        gateway = FeishuGateway.__new__(FeishuGateway)
        gateway.client = SimpleNamespace(
            docx=SimpleNamespace(
                v1=SimpleNamespace(
                    document_block_children=SimpleNamespace(create=create_children),
                    document_block=SimpleNamespace(patch=patch_block),
                )
            ),
            drive=SimpleNamespace(
                v1=SimpleNamespace(media=SimpleNamespace(upload_all=upload_all))
            ),
        )
        image_path = (
            Path(__file__).resolve().parents[1]
            / "assets"
            / "images"
            / "clues"
            / "echo-future-log-v1.png"
        )

        gateway._write_document_contents(
            "doc_1",
            "线索正文",
            source="导航系统",
            sections=[{"heading": "记录", "body": "七分钟后的日志"}],
            closing_note="继续核对时间戳",
            image_path=image_path,
        )

        upload_request = upload_all.call_args.args[0]
        self.assertEqual(
            upload_request.request_body.parent_node,
            "image_block_1",
        )
        self.assertEqual(upload_request.request_body.parent_type, "docx_image")
        patch_request = patch_block.call_args.args[0]
        self.assertEqual(patch_request.document_id, "doc_1")
        self.assertEqual(patch_request.block_id, "image_block_1")
        self.assertEqual(
            patch_request.request_body.replace_image.token,
            "box_image_token",
        )


if __name__ == "__main__":
    unittest.main()
