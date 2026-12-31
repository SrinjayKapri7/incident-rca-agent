"""The model that the agent uses. The key comes from .env (OPENAI_API_KEY)."""
import os

from dotenv import load_dotenv
from langchain_openai import ChatOpenAI

load_dotenv()


def chat_model(max_tokens: int = 500) -> ChatOpenAI:
    return ChatOpenAI(
        model=os.getenv("OPENAI_MODEL", "gpt-6-luna"),
        reasoning_effort="none",
        temperature=0,
        max_tokens=max_tokens,
        timeout=30,
        max_retries=2,
    )