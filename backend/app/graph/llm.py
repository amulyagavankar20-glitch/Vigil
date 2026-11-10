from app.core.config import Settings


def make_llm(settings: Settings):
    """Groq-hosted gpt-oss by default. Swap this one function to change provider later."""
    if settings.llm_provider == "oracle":
        # Offline demo/e2e mode: answers the golden-set questions with their gold SQL, refuses everything else.
        from evals.oracle import OracleLLM
        from evals.runner import load_cases
        from pathlib import Path

        return OracleLLM(load_cases(Path(__file__).resolve().parents[2] / "evals" / "golden.json"), strict=False)
    if not settings.groq_api_key:
        raise RuntimeError("GROQ_API_KEY is not set (or set LLM_PROVIDER=oracle for the offline demo)")
    from langchain_groq import ChatGroq

    return ChatGroq(
        model=settings.llm_model,
        api_key=settings.groq_api_key,
        temperature=settings.llm_temperature,
        max_retries=2,
    )
