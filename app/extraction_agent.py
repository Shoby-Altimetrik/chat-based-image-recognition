from __future__ import annotations

import os

from agents import Agent, Runner, function_tool
from pydantic import BaseModel

from .pdf_extractor import ExtractionResult, extract_images

DEFAULT_EXTRACTION_MODEL = "gpt-4o-mini"


class ExtractionAgentOutput(BaseModel):
    status: str
    summary: str


def _clean_summary(text: str) -> str:
    return " ".join(text.split())


async def extract_images_with_agent(pdf_bytes: bytes) -> ExtractionResult:
    """
    Run PDF image extraction through an Agents SDK orchestrator.
    Falls back to direct extraction when agent execution is unavailable.
    """

    if not os.getenv("OPENAI_API_KEY"):
        result = extract_images(pdf_bytes)
        result.logs.append("Extraction agent skipped: OPENAI_API_KEY is not set.")
        return result

    model = os.getenv("OPENAI_EXTRACTION_MODEL", DEFAULT_EXTRACTION_MODEL)
    capture: dict[str, ExtractionResult] = {}

    @function_tool
    def run_pdf_extraction() -> str:
        extraction = extract_images(pdf_bytes)
        capture["result"] = extraction
        return f"Extraction tool complete: produced {len(extraction.images)} image result(s)."

    agent = Agent(
        name="PDFImageExtractorAgent",
        model=model,
        instructions=(
            "You orchestrate PDF image extraction. "
            "Always call the run_pdf_extraction tool exactly once, then respond with a short summary."
        ),
        tools=[run_pdf_extraction],
        output_type=ExtractionAgentOutput,
    )

    try:
        run_result = await Runner.run(
            agent,
            "Start extraction for the uploaded PDF and summarize the outcome.",
            max_turns=3,
        )
    except Exception as exc:  # pragma: no cover - network/model failures
        result = extract_images(pdf_bytes)
        result.logs.append(f"Extraction agent failed ({exc}); fallback extractor used.")
        return result

    extraction = capture.get("result")
    if extraction is None:
        result = extract_images(pdf_bytes)
        result.logs.append("Extraction agent did not invoke tool; fallback extractor used.")
        return result

    output = run_result.final_output
    if isinstance(output, ExtractionAgentOutput):
        summary = _clean_summary(output.summary)
        status = _clean_summary(output.status)
        extraction.logs.append(f"Extraction agent status: {status}.")
        if summary:
            extraction.logs.append(f"Extraction agent summary: {summary}")
    else:
        extraction.logs.append("Extraction agent completed.")

    return extraction
