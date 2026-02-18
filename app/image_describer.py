from __future__ import annotations

import asyncio
import os
from typing import List, Optional

from agents import Agent, Runner
from pydantic import BaseModel

from .judge_agent import DEFAULT_JUDGE_MODEL, build_judge_agent, judge_caption_with_agent
from .models import ImageRecord

DEFAULT_VISION_MODEL = "gpt-4o-mini"
DEFAULT_CONCURRENCY = 2
DEFAULT_MAX_DESCRIPTION_LENGTH = 320


class ImageDescriptionOutput(BaseModel):
    description: str


def _parse_int(value: Optional[str], default: int) -> int:
    if value is None:
        return default
    try:
        return max(1, int(value))
    except ValueError:
        return default


def _resolve_max_images(total_images: int) -> int:
    raw_value = os.getenv("OPENAI_DESCRIBE_MAX_IMAGES")
    if raw_value is None or raw_value.strip() == "":
        return total_images

    try:
        parsed = int(raw_value)
    except ValueError:
        return total_images

    if parsed <= 0:
        return total_images
    return min(total_images, parsed)


def _clean_description(text: str) -> str:
    compact = " ".join(text.split())
    if len(compact) <= DEFAULT_MAX_DESCRIPTION_LENGTH:
        return compact
    return f"{compact[:DEFAULT_MAX_DESCRIPTION_LENGTH - 3].rstrip()}..."


def _parse_bool(value: Optional[str], default: bool) -> bool:
    if value is None:
        return default
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    return default


def _build_caption_agent(model: str) -> Agent[None]:
    return Agent(
        name="PDFImageCaptioner",
        model=model,
        instructions=(
            "You caption extracted PDF images for end users. "
            "Write one or two concise sentences describing visible content. "
            "Mention notable text, charts, tables, or objects when present."
        ),
        output_type=ImageDescriptionOutput,
    )


async def _describe_single_image(
    caption_agent: Agent[None],
    judge_agent: Optional[Agent[None]],
    image: ImageRecord,
    index: int,
    logs: List[str],
    semaphore: asyncio.Semaphore,
) -> None:
    description: str
    if image.description:
        description = _clean_description(image.description)
        image.description = description
        logs.append(f"Image {index + 1}: using existing caption.")
    else:
        user_input = [
            {
                "role": "user",
                "content": [
                    {
                        "type": "input_text",
                        "text": (
                            "Describe this extracted PDF image for a user. "
                            f"It came from page {image.page}."
                        ),
                    },
                    {
                        "type": "input_image",
                        "image_url": image.data_url,
                        "detail": "low",
                    },
                ],
            }
        ]

        async with semaphore:
            logs.append(f"Image {index + 1}: requesting caption via Agents SDK.")
            try:
                result = await Runner.run(caption_agent, user_input, max_turns=1)
            except Exception as exc:  # pragma: no cover - network/model failures
                logs.append(f"Image {index + 1}: caption generation failed ({exc}).")
                return

        output = result.final_output
        if isinstance(output, ImageDescriptionOutput):
            description = output.description
        else:
            description = str(output)

        description = _clean_description(description)
        if not description:
            logs.append(f"Image {index + 1}: caption generation returned empty output.")
            return

        # Publish draft immediately so UI polling can show live progress per image.
        image.description = description
        image.judge_score = None
        logs.append(f"Image {index + 1}: draft caption generated.")

    if judge_agent is not None:
        logs.append(f"Image {index + 1}: running LLM judge.")
        async with semaphore:
            description, judge_score = await judge_caption_with_agent(
                judge_agent, image, description, index, logs
            )
            image.description = description
            image.judge_score = judge_score

    logs.append(f"Image {index + 1}: caption finalized.")


async def describe_images_with_llm(images: List[ImageRecord], logs: List[str]) -> None:
    """Populate ImageRecord.description values using OpenAI Agents SDK."""

    if not images:
        logs.append("Agent caption step skipped: no images extracted.")
        return

    if not os.getenv("OPENAI_API_KEY"):
        logs.append("Agent captions skipped: OPENAI_API_KEY is not set.")
        return

    model = os.getenv("OPENAI_VISION_MODEL", DEFAULT_VISION_MODEL)
    judge_enabled = _parse_bool(os.getenv("OPENAI_JUDGE_ENABLED"), True)
    judge_model = os.getenv("OPENAI_JUDGE_MODEL", DEFAULT_JUDGE_MODEL)
    max_images = _resolve_max_images(len(images))
    concurrency = _parse_int(os.getenv("OPENAI_DESCRIBE_CONCURRENCY"), DEFAULT_CONCURRENCY)

    target_count = max_images
    if target_count < len(images):
        logs.append(
            f"Agent caption limit active: describing first {target_count} of {len(images)} image(s)."
        )

    logs.append(f"Starting agent captions with model '{model}' ({target_count} image(s)).")
    if judge_enabled:
        logs.append(f"LLM judge enabled with model '{judge_model}'.")
    else:
        logs.append("LLM judge disabled (OPENAI_JUDGE_ENABLED=false).")

    caption_agent = _build_caption_agent(model)
    judge_agent = build_judge_agent(judge_model) if judge_enabled else None
    semaphore = asyncio.Semaphore(concurrency)

    await asyncio.gather(
        *(
            _describe_single_image(caption_agent, judge_agent, images[index], index, logs, semaphore)
            for index in range(target_count)
        )
    )

    if target_count < len(images):
        for index in range(target_count, len(images)):
            logs.append(f"Image {index + 1}: skipped by max-image limit.")

    logs.append("Agent caption step complete.")
