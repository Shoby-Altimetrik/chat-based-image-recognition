from __future__ import annotations

from typing import List, Optional, Tuple

from agents import Agent, Runner
from pydantic import BaseModel

from .models import ImageRecord

DEFAULT_JUDGE_MODEL = "gpt-4o-mini"
DEFAULT_MAX_DESCRIPTION_LENGTH = 320


class ImageJudgeOutput(BaseModel):
    approved: bool
    score: int
    final_description: str
    feedback: str


def _clean_description(text: str) -> str:
    compact = " ".join(text.split())
    if len(compact) <= DEFAULT_MAX_DESCRIPTION_LENGTH:
        return compact
    return f"{compact[:DEFAULT_MAX_DESCRIPTION_LENGTH - 3].rstrip()}..."


def build_judge_agent(model: str) -> Agent[None]:
    return Agent(
        name="PDFImageCaptionJudge",
        model=model,
        instructions=(
            "You are an LLM judge for image captions. "
            "Evaluate whether the draft caption is accurate, specific, and concise for the image. "
            "Set score as an integer from 0 to 10. "
            "Return approved=true only if it is already strong and accurate. "
            "If not approved, provide an improved final_description that is one or two concise sentences."
        ),
        output_type=ImageJudgeOutput,
    )


async def judge_caption_with_agent(
    judge_agent: Agent[None],
    image: ImageRecord,
    description: str,
    index: int,
    logs: List[str],
) -> Tuple[str, Optional[int]]:
    judge_input = [
        {
            "role": "user",
            "content": [
                {
                    "type": "input_text",
                    "text": (
                        "Judge this draft caption for the provided image and improve it if needed.\n"
                        f"Draft caption: {description}\n"
                        f"Page number: {image.page}"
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

    try:
        judge_result = await Runner.run(judge_agent, judge_input, max_turns=1)
    except Exception as exc:  # pragma: no cover - network/model failures
        logs.append(f"Image {index + 1}: judge failed ({exc}); keeping draft caption.")
        return description, None

    output = judge_result.final_output
    if not isinstance(output, ImageJudgeOutput):
        logs.append(f"Image {index + 1}: judge returned unexpected output; keeping draft caption.")
        return description, None

    judged = _clean_description(output.final_description or "")
    if not judged:
        logs.append(f"Image {index + 1}: judge returned empty final caption; keeping draft caption.")
        return description, None

    score = max(0, min(10, int(output.score)))
    verdict = "approved" if output.approved else "revised"
    logs.append(f"Image {index + 1}: judge {verdict} caption (score={score}/10).")
    return judged, score
