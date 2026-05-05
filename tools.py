import operator
import os
from typing import Optional, Annotated, List, TypedDict

import chromadb
from dotenv import load_dotenv
from langchain_core.tools import tool
from pydantic import BaseModel, Field
from langchain_google_genai import GoogleGenerativeAIEmbeddings
from langchain_community.vectorstores import Chroma
from langchain_core.messages import BaseMessage

load_dotenv()

# Configuration for retrieval — local persist (dev) or Chroma HTTP server (Docker / compose)
DB_DIR = "./chroma_db"
embeddings = GoogleGenerativeAIEmbeddings(model="models/gemini-embedding-001")
_chroma_host = os.getenv("CHROMA_HOST", "").strip()
_chroma_port = int(os.getenv("CHROMA_PORT", "8000"))
if _chroma_host:
    _client = chromadb.HttpClient(host=_chroma_host, port=_chroma_port)
    vector_db = Chroma(
        client=_client,
        collection_name="health_core_vault",
        embedding_function=embeddings,
    )
else:
    vector_db = Chroma(
        persist_directory=DB_DIR,
        collection_name="health_core_vault",
        embedding_function=embeddings,
    )


class AgentState(TypedDict):
    """Shared graph state for Health-Core agents."""

    # Annotating with operator.add allows messages to be appended rather than overwritten
    messages: Annotated[List[BaseMessage], operator.add]
    triage_category: str  # "physical", "mental", or "emergency"


class SearchInput(BaseModel):
    query: str = Field(description="The medical symptom or protocol to look up")
    domain: Optional[str] = Field(
        default=None,
        description="Filter by 'physical' or 'mental' if known",
    )
 
 
@tool("clinical_vault_search", args_schema=SearchInput)
def clinical_vault_search(query: str, domain: Optional[str] = None) -> str:
    """Searches the Clinical Safety Vault for grounded medical protocols and guidelines."""
    search_filter = {"domain": domain} if domain else None
    results = vector_db.similarity_search(query, k=3, filter=search_filter)
    return "\n\n".join(doc.page_content for doc in results)
 
 
@tool("emergency_scanner")
def emergency_scanner(text: str) -> str:
    """Scans the user's input for high-risk 'Red Flag' keywords like chest pain or suicidal thoughts."""
    red_flags = [
        "chest pain",
        "shortness of breath",
        "suicidal",
        "unconscious",
        "heavy bleeding",
    ]
    found = [flag for flag in red_flags if flag in text.lower()]
    if found:
        return (
            f"CRITICAL: Emergency detected due to keywords: {found}. "
            "Escalate to Human Override immediately."
        )
    return "Status: Stable. No immediate red flags detected."
 
