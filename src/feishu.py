from __future__ import annotations

import json
import logging
from collections.abc import Callable
from pathlib import Path

import lark_oapi as lark
from lark_oapi.api.im.v1 import (
    CreateChatRequest,
    CreateChatRequestBody,
    CreateFileRequest,
    CreateFileRequestBody,
    CreateImageRequest,
    CreateImageRequestBody,
    CreateMessageRequest,
    CreateMessageRequestBody,
    DeleteChatRequest,
    DeleteChatMembersRequest,
    DeleteChatMembersRequestBody,
    DeleteTabsChatTabRequest,
    DeleteTabsChatTabRequestBody,
    GetChatRequest,
    P2ImMessageReceiveV1,
    PatchMessageRequest,
    PatchMessageRequestBody,
    ReplyMessageRequest,
    ReplyMessageRequestBody,
    UpdateChatRequest,
    UpdateChatRequestBody,
)
from lark_oapi.api.docx.v1 import (
    Block,
    CreateDocumentBlockChildrenRequest,
    CreateDocumentBlockChildrenRequestBody,
    CreateDocumentRequest,
    CreateDocumentRequestBody,
    Image as DocxImage,
    PatchDocumentBlockRequest,
    ReplaceImageRequest,
    Text,
    TextElement,
    TextRun,
    UpdateBlockRequest,
)
from lark_oapi.api.drive.v1 import (
    BatchQueryMetaRequest,
    BaseMember,
    CreatePermissionMemberRequest,
    DeleteFileRequest,
    DeletePermissionMemberRequest,
    DeletePermissionMemberRequestBody,
    MetaRequest,
    RequestDoc,
    UploadAllMediaRequest,
    UploadAllMediaRequestBody,
)
from lark_oapi.api.contact.v3 import GetUserRequest
from lark_oapi.event.callback.model.p2_card_action_trigger import (
    P2CardActionTrigger,
    P2CardActionTriggerResponse,
)

from .config import Settings
from .cards import build_document_clue_card, build_npc_card
from .card_styles import prepare_card_for_delivery
from .npc import NpcProfile

LOGGER = logging.getLogger(__name__)
MessageHandler = Callable[[P2ImMessageReceiveV1], None]
CardActionHandler = Callable[[P2CardActionTrigger], P2CardActionTriggerResponse]


class FeishuGateway:
    """Small Feishu adapter; game code never calls the SDK directly."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.client = (
            lark.Client.builder()
            .app_id(settings.app_id)
            .app_secret(settings.app_secret)
            .log_level(lark.LogLevel.WARNING)
            .build()
        )

    @staticmethod
    def _card_content(card: dict, *, force_schema_v2: bool = False) -> str:
        return json.dumps(
            prepare_card_for_delivery(card, force_schema_v2=force_schema_v2),
            ensure_ascii=False,
        )

    @staticmethod
    def _ensure_success(response: object, action: str) -> None:
        if not response.success():
            raise RuntimeError(
                f"{action}失败：code={response.code}, msg={response.msg}, "
                f"log_id={response.get_log_id()}"
            )

    def reply_text(self, message_id: str, text: str) -> None:
        body = (
            ReplyMessageRequestBody.builder()
            .msg_type("text")
            .content(json.dumps({"text": text}, ensure_ascii=False))
            .build()
        )
        request = (
            ReplyMessageRequest.builder()
            .message_id(message_id)
            .request_body(body)
            .build()
        )
        response = self.client.im.v1.message.reply(request)
        self._ensure_success(response, "飞书回复")

    def get_user_display_name(self, open_id: str) -> str:
        request = (
            GetUserRequest.builder()
            .user_id_type("open_id")
            .user_id(open_id)
            .build()
        )
        response = self.client.contact.v3.user.get(request)
        self._ensure_success(response, "读取飞书用户名称")
        user = response.data.user if response.data else None
        if user is None:
            raise RuntimeError("读取飞书用户名称失败：响应中没有用户信息")
        display_name = user.name or user.nickname or user.en_name
        if not display_name:
            raise RuntimeError("读取飞书用户名称失败：用户没有可用名称")
        return str(display_name).strip()

    def reply_card(self, message_id: str, card: dict) -> str:
        body = (
            ReplyMessageRequestBody.builder()
            .msg_type("interactive")
            .content(self._card_content(card))
            .build()
        )
        request = (
            ReplyMessageRequest.builder()
            .message_id(message_id)
            .request_body(body)
            .build()
        )
        response = self.client.im.v1.message.reply(request)
        self._ensure_success(response, "发送交互卡片")
        return response.data.message_id

    @staticmethod
    def _build_progress_card(
        text: str,
        *,
        streaming: bool,
        schema_v2: bool = False,
    ) -> dict:
        content = f"{text} ▌" if streaming else text
        card = {
            "config": {"wide_screen_mode": True},
            "elements": [{"tag": "markdown", "content": content}],
        }
        return (
            prepare_card_for_delivery(card, force_schema_v2=True)
            if schema_v2
            else card
        )

    def reply_progress_card(self, message_id: str, text: str) -> str:
        body = (
            ReplyMessageRequestBody.builder()
            .msg_type("interactive")
            .content(
                json.dumps(
                    self._build_progress_card(text, streaming=True),
                    ensure_ascii=False,
                )
            )
            .build()
        )
        request = (
            ReplyMessageRequest.builder()
            .message_id(message_id)
            .request_body(body)
            .build()
        )
        response = self.client.im.v1.message.reply(request)
        self._ensure_success(response, "发送生成中卡片")
        return response.data.message_id

    def send_progress_card(
        self,
        receive_id_type: str,
        receive_id: str,
        text: str,
    ) -> str:
        return self.send_card(
            receive_id_type,
            receive_id,
            self._build_progress_card(text, streaming=True),
        )

    def update_progress_card(
        self,
        message_id: str,
        text: str,
        *,
        streaming: bool,
        schema_v2: bool = False,
    ) -> None:
        body = (
            PatchMessageRequestBody.builder()
            .content(
                json.dumps(
                    self._build_progress_card(
                        text,
                        streaming=streaming,
                        schema_v2=schema_v2,
                    ),
                    ensure_ascii=False,
                )
            )
            .build()
        )
        request = (
            PatchMessageRequest.builder()
            .message_id(message_id)
            .request_body(body)
            .build()
        )
        response = self.client.im.v1.message.patch(request)
        self._ensure_success(response, "更新生成中卡片")

    def update_card(
        self,
        message_id: str,
        card: dict,
        *,
        schema_v2: bool = False,
    ) -> None:
        body = (
            PatchMessageRequestBody.builder()
            .content(self._card_content(card, force_schema_v2=schema_v2))
            .build()
        )
        request = (
            PatchMessageRequest.builder()
            .message_id(message_id)
            .request_body(body)
            .build()
        )
        response = self.client.im.v1.message.patch(request)
        self._ensure_success(response, "更新交互卡片")

    def create_chat(
        self,
        name: str,
        user_open_ids: list[str],
        *,
        single_player: bool = False,
    ) -> str:
        body = (
            CreateChatRequestBody.builder()
            .name(name)
            .chat_mode("group")
            .chat_type("private")
            .user_id_list(user_open_ids)
            .build()
        )
        request = (
            CreateChatRequest.builder()
            .user_id_type("open_id")
            .request_body(body)
            .build()
        )
        response = self.client.im.v1.chat.create(request)
        self._ensure_success(response, "创建群聊")
        chat_id = response.data.chat_id
        if single_player:
            self.configure_single_player_chat(chat_id)
        return chat_id

    def configure_single_player_chat(self, chat_id: str) -> None:
        body = (
            UpdateChatRequestBody.builder()
            .add_member_permission("only_owner")
            .share_card_permission("not_allowed")
            .edit_permission("only_owner")
            .membership_approval("approval_required")
            .join_message_visibility("only_owner")
            .leave_message_visibility("only_owner")
            .build()
        )
        request = (
            UpdateChatRequest.builder()
            .chat_id(chat_id)
            .user_id_type("open_id")
            .request_body(body)
            .build()
        )
        response = self.client.im.v1.chat.update(request)
        self._ensure_success(response, "锁定单人游戏群")

    def update_chat_title(self, chat_id: str, title: str) -> None:
        body = UpdateChatRequestBody.builder().name(title).build()
        request = (
            UpdateChatRequest.builder()
            .chat_id(chat_id)
            .user_id_type("open_id")
            .request_body(body)
            .build()
        )
        response = self.client.im.v1.chat.update(request)
        self._ensure_success(response, "更新群聊标题")

    def get_chat_user_count(self, chat_id: str) -> int:
        request = (
            GetChatRequest.builder()
            .chat_id(chat_id)
            .user_id_type("open_id")
            .build()
        )
        response = self.client.im.v1.chat.get(request)
        self._ensure_success(response, "读取单人游戏群成员数")
        return int(getattr(response.data, "user_count", 0) or 0)

    def delete_chat_tabs(self, chat_id: str, tab_ids: list[str]) -> None:
        if not tab_ids:
            return
        body = DeleteTabsChatTabRequestBody.builder().tab_ids(tab_ids).build()
        request = (
            DeleteTabsChatTabRequest.builder()
            .chat_id(chat_id)
            .request_body(body)
            .build()
        )
        response = self.client.im.v1.chat_tab.delete_tabs(request)
        self._ensure_success(response, "删除群公告标签页")

    def send_text(self, receive_id_type: str, receive_id: str, text: str) -> str:
        body = (
            CreateMessageRequestBody.builder()
            .receive_id(receive_id)
            .msg_type("text")
            .content(json.dumps({"text": text}, ensure_ascii=False))
            .build()
        )
        request = (
            CreateMessageRequest.builder()
            .receive_id_type(receive_id_type)
            .request_body(body)
            .build()
        )
        response = self.client.im.v1.message.create(request)
        self._ensure_success(response, "发送消息")
        return response.data.message_id

    def send_card(
        self,
        receive_id_type: str,
        receive_id: str,
        card: dict,
    ) -> str:
        body = (
            CreateMessageRequestBody.builder()
            .receive_id(receive_id)
            .msg_type("interactive")
            .content(self._card_content(card))
            .build()
        )
        request = (
            CreateMessageRequest.builder()
            .receive_id_type(receive_id_type)
            .request_body(body)
            .build()
        )
        response = self.client.im.v1.message.create(request)
        self._ensure_success(response, "发送交互卡片")
        return response.data.message_id

    def upload_message_image(self, image_path: Path) -> str:
        with image_path.open("rb") as image_file:
            body = (
                CreateImageRequestBody.builder()
                .image_type("message")
                .image(image_file)
                .build()
            )
            request = CreateImageRequest.builder().request_body(body).build()
            response = self.client.im.v1.image.create(request)
        self._ensure_success(response, "上传图片")
        return response.data.image_key

    def send_image(
        self, receive_id_type: str, receive_id: str, image_key: str
    ) -> str:
        body = (
            CreateMessageRequestBody.builder()
            .receive_id(receive_id)
            .msg_type("image")
            .content(json.dumps({"image_key": image_key}))
            .build()
        )
        request = (
            CreateMessageRequest.builder()
            .receive_id_type(receive_id_type)
            .request_body(body)
            .build()
        )
        response = self.client.im.v1.message.create(request)
        self._ensure_success(response, "发送图片")
        return response.data.message_id

    def upload_audio(self, audio_path: Path, duration_ms: int) -> str:
        with audio_path.open("rb") as audio_file:
            body = (
                CreateFileRequestBody.builder()
                .file_type("opus")
                .file_name(audio_path.name)
                .duration(duration_ms)
                .file(audio_file)
                .build()
            )
            request = CreateFileRequest.builder().request_body(body).build()
            response = self.client.im.v1.file.create(request)
        self._ensure_success(response, "上传 NPC 语音")
        return response.data.file_key

    def reply_audio(self, message_id: str, file_key: str) -> str:
        body = (
            ReplyMessageRequestBody.builder()
            .msg_type("audio")
            .content(json.dumps({"file_key": file_key}, ensure_ascii=False))
            .build()
        )
        request = (
            ReplyMessageRequest.builder()
            .message_id(message_id)
            .request_body(body)
            .build()
        )
        response = self.client.im.v1.message.reply(request)
        self._ensure_success(response, "发送 NPC 语音")
        return response.data.message_id

    def send_image_card(
        self,
        receive_id_type: str,
        receive_id: str,
        image_key: str,
        *,
        title: str,
        caption: str,
        alt_text: str,
    ) -> str:
        card = {
            "config": {"wide_screen_mode": True},
            "header": {
                "template": "blue",
                "title": {"tag": "plain_text", "content": title},
            },
            "elements": [
                {
                    "tag": "img",
                    "img_key": image_key,
                    "alt": {"tag": "plain_text", "content": alt_text},
                    "mode": "fit_horizontal",
                    "preview": True,
                },
                {"tag": "markdown", "content": caption},
            ],
        }
        body = (
            CreateMessageRequestBody.builder()
            .receive_id(receive_id)
            .msg_type("interactive")
            .content(self._card_content(card))
            .build()
        )
        request = (
            CreateMessageRequest.builder()
            .receive_id_type(receive_id_type)
            .request_body(body)
            .build()
        )
        response = self.client.im.v1.message.create(request)
        self._ensure_success(response, "发送图片卡片")
        return response.data.message_id

    def send_npc_card(
        self,
        receive_id_type: str,
        receive_id: str,
        profile: NpcProfile,
        *,
        dialogue: str,
        scene_name: str,
        visibility: str,
        message_type: str = "npc_dialogue",
    ) -> str:
        card = build_npc_card(
            profile,
            dialogue=dialogue,
            scene_name=scene_name,
            visibility=visibility,
            message_type=message_type,
        )
        body = (
            CreateMessageRequestBody.builder()
            .receive_id(receive_id)
            .msg_type("interactive")
            .content(self._card_content(card))
            .build()
        )
        request = (
            CreateMessageRequest.builder()
            .receive_id_type(receive_id_type)
            .request_body(body)
            .build()
        )
        response = self.client.im.v1.message.create(request)
        self._ensure_success(response, "发送 NPC 卡片")
        return response.data.message_id

    def update_npc_card(
        self,
        message_id: str,
        profile: NpcProfile,
        *,
        dialogue: str,
        scene_name: str,
        visibility: str,
        message_type: str = "npc_dialogue",
    ) -> None:
        card = build_npc_card(
            profile,
            dialogue=dialogue,
            scene_name=scene_name,
            visibility=visibility,
            message_type=message_type,
        )
        body = (
            PatchMessageRequestBody.builder()
            .content(self._card_content(card))
            .build()
        )
        request = (
            PatchMessageRequest.builder()
            .message_id(message_id)
            .request_body(body)
            .build()
        )
        response = self.client.im.v1.message.patch(request)
        self._ensure_success(response, "更新 NPC 卡片")

    def send_document_clue_card(
        self,
        receive_id_type: str,
        receive_id: str,
        *,
        title: str,
        document_url: str,
        summary: str | None = None,
        private_clue: bool = True,
    ) -> str:
        card = build_document_clue_card(
            title=title,
            document_url=document_url,
            summary=summary,
            private_clue=private_clue,
        )
        body = (
            CreateMessageRequestBody.builder()
            .receive_id(receive_id)
            .msg_type("interactive")
            .content(self._card_content(card))
            .build()
        )
        request = (
            CreateMessageRequest.builder()
            .receive_id_type(receive_id_type)
            .request_body(body)
            .build()
        )
        response = self.client.im.v1.message.create(request)
        self._ensure_success(response, "发送私人线索卡片")
        return response.data.message_id

    @staticmethod
    def _docx_text(content: str) -> Text:
        text_run = TextRun.builder().content(content).build()
        element = TextElement.builder().text_run(text_run).build()
        return Text.builder().elements([element]).build()

    def create_document(
        self,
        title: str,
        content: str,
        *,
        source: str | None = None,
        sections: list[dict[str, str]] | None = None,
        closing_note: str | None = None,
        image_path: Path | None = None,
    ) -> str:
        create_request = (
            CreateDocumentRequest.builder()
            .request_body(CreateDocumentRequestBody.builder().title(title).build())
            .build()
        )
        create_response = self.client.docx.v1.document.create(create_request)
        self._ensure_success(create_response, "创建文档")
        document_id = create_response.data.document.document_id

        try:
            self._write_document_contents(
                document_id,
                content,
                source=source,
                sections=sections,
                closing_note=closing_note,
                image_path=image_path,
            )
        except Exception:
            try:
                self.delete_document(document_id)
            except Exception:
                LOGGER.exception("回收未完成的文档失败：document_id=%s", document_id)
            raise
        return document_id

    def _write_document_contents(
        self,
        document_id: str,
        content: str,
        *,
        source: str | None,
        sections: list[dict[str, str]] | None,
        closing_note: str | None,
        image_path: Path | None,
    ) -> None:
        blocks: list[Block] = []
        if source:
            blocks.append(
                Block.builder()
                .block_type(2)
                .text(self._docx_text(f"来源：{source}"))
                .build()
            )
        if image_path:
            blocks.append(
                Block.builder()
                .block_type(27)
                .image(DocxImage.builder().build())
                .build()
            )
        if sections:
            for section in sections:
                blocks.extend(
                    [
                        Block.builder()
                        .block_type(4)
                        .heading2(self._docx_text(section["heading"]))
                        .build(),
                        Block.builder()
                        .block_type(2)
                        .text(self._docx_text(section["body"]))
                        .build(),
                    ]
                )
        else:
            blocks.append(
                Block.builder().block_type(2).text(self._docx_text(content)).build()
            )
        if closing_note:
            blocks.append(
                Block.builder()
                .block_type(2)
                .text(self._docx_text(f"留意：{closing_note}"))
                .build()
            )
        children_body = (
            CreateDocumentBlockChildrenRequestBody.builder()
            .children(blocks)
            .index(0)
            .build()
        )
        children_request = (
            CreateDocumentBlockChildrenRequest.builder()
            .document_id(document_id)
            .block_id(document_id)
            .document_revision_id(-1)
            .request_body(children_body)
            .build()
        )
        children_response = self.client.docx.v1.document_block_children.create(
            children_request
        )
        self._ensure_success(children_response, "写入文档")

        if image_path:
            image_block = next(
                (
                    block
                    for block in (children_response.data.children or [])
                    if block.block_type == 27
                ),
                None,
            )
            if image_block is None or not image_block.block_id:
                raise RuntimeError("写入文档图片失败：飞书未返回图片块")
            with image_path.open("rb") as image_file:
                upload_body = (
                    UploadAllMediaRequestBody.builder()
                    .file_name(image_path.name)
                    .parent_type("docx_image")
                    .parent_node(image_block.block_id)
                    .size(image_path.stat().st_size)
                    .file(image_file)
                    .build()
                )
                upload_request = (
                    UploadAllMediaRequest.builder()
                    .request_body(upload_body)
                    .build()
                )
                upload_response = self.client.drive.v1.media.upload_all(
                    upload_request
                )
                self._ensure_success(upload_response, "上传文档图片")
                file_token = getattr(
                    getattr(upload_response, "data", None),
                    "file_token",
                    None,
                )
                if not file_token:
                    raise RuntimeError("上传文档图片失败：飞书未返回图片 token")

            # Uploading stores the media under the image block. Explicitly replacing
            # the block image makes the returned token authoritative; otherwise some
            # Docx clients keep rendering the empty placeholder created above.
            replace_body = (
                UpdateBlockRequest.builder()
                .replace_image(
                    ReplaceImageRequest.builder().token(file_token).build()
                )
                .build()
            )
            replace_request = (
                PatchDocumentBlockRequest.builder()
                .document_id(document_id)
                .block_id(image_block.block_id)
                .document_revision_id(-1)
                .request_body(replace_body)
                .build()
            )
            replace_response = self.client.docx.v1.document_block.patch(
                replace_request
            )
            self._ensure_success(replace_response, "绑定文档图片")

    def grant_document_view(self, document_id: str, open_id: str) -> None:
        member = (
            BaseMember.builder()
            .member_type("openid")
            .member_id(open_id)
            .perm("view")
            .perm_type("container")
            .type("user")
            .build()
        )
        request = (
            CreatePermissionMemberRequest.builder()
            .token(document_id)
            .type("docx")
            .need_notification(True)
            .request_body(member)
            .build()
        )
        response = self.client.drive.v1.permission_member.create(request)
        self._ensure_success(response, "授予文档权限")

    def get_document_url(self, document_id: str) -> str:
        request_doc = (
            RequestDoc.builder().doc_token(document_id).doc_type("docx").build()
        )
        body = (
            MetaRequest.builder().request_docs([request_doc]).with_url(True).build()
        )
        request = BatchQueryMetaRequest.builder().request_body(body).build()
        response = self.client.drive.v1.meta.batch_query(request)
        self._ensure_success(response, "获取文档链接")
        if not response.data.metas or not response.data.metas[0].url:
            raise RuntimeError("获取文档链接失败：飞书未返回 URL")
        return response.data.metas[0].url

    def delete_chat(self, chat_id: str) -> None:
        request = DeleteChatRequest.builder().chat_id(chat_id).build()
        response = self.client.im.v1.chat.delete(request)
        self._ensure_success(response, "解散群聊")

    def remove_chat_members(self, chat_id: str, user_open_ids: list[str]) -> None:
        body = DeleteChatMembersRequestBody.builder().id_list(user_open_ids).build()
        request = (
            DeleteChatMembersRequest.builder()
            .chat_id(chat_id)
            .member_id_type("open_id")
            .request_body(body)
            .build()
        )
        response = self.client.im.v1.chat_members.delete(request)
        self._ensure_success(response, "移出游戏群")

    def delete_document(self, document_id: str) -> None:
        request = (
            DeleteFileRequest.builder()
            .file_token(document_id)
            .type("docx")
            .async_(False)
            .build()
        )
        response = self.client.drive.v1.file.delete(request)
        self._ensure_success(response, "删除文档")

    def revoke_document_access(self, document_id: str, open_id: str) -> None:
        body = (
            DeletePermissionMemberRequestBody.builder()
            .type("user")
            .perm_type("container")
            .build()
        )
        request = (
            DeletePermissionMemberRequest.builder()
            .token(document_id)
            .member_id(open_id)
            .member_type("openid")
            .type("docx")
            .request_body(body)
            .build()
        )
        response = self.client.drive.v1.permission_member.delete(request)
        self._ensure_success(response, "撤销文档权限")

    def start_long_connection(
        self,
        handler: MessageHandler,
        card_action_handler: CardActionHandler | None = None,
    ) -> None:
        builder = lark.EventDispatcherHandler.builder("", "")
        builder.register_p2_im_message_receive_v1(handler)
        if card_action_handler is not None:
            builder.register_p2_card_action_trigger(card_action_handler)
        event_handler = builder.build()
        LOGGER.info("正在连接飞书长连接……")
        ws_client = lark.ws.Client(
            self.settings.app_id,
            self.settings.app_secret,
            event_handler=event_handler,
            log_level=lark.LogLevel.WARNING,
        )
        ws_client.start()
