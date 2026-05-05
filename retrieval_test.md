 ## Retrieval Test for Clinical Safety Vault
 
 This document describes how to verify that the RAG-based Clinical Safety Vault can retrieve medical facts and perform metadata-filtered search.
 
 ### Setup
 
 1. Ensure you have run `ingest_data.py` successfully so that the Chroma database is created in `./chroma_db`.
 2. Ensure your OpenAI API key is configured in the environment so `OpenAIEmbeddings` can work.
 
 ### Query 1: General Retrieval
 
 - **Input:** "What are the protocols for high fever?"
 - **Expected Behavior:** The top retrieved chunks should come from `Sample_Protocol.txt`, describing the protocol for acute respiratory infection with high fever and cough.
 
 Example test snippet:
 
 ```python
 from langchain_openai import OpenAIEmbeddings
 from langchain_community.vectorstores import Chroma
 
 DB_DIR = "./chroma_db"
 
 # Reload the Clinical Safety Vault
 vector_db = Chroma(
     embedding_function=OpenAIEmbeddings(),
     persist_directory=DB_DIR,
     collection_name="health_core_vault",
 )
 
 results = vector_db.similarity_search(
     "What are the protocols for high fever?",
     k=3,
 )
 
 for i, doc in enumerate(results, start=1):
     print(f"Result {i}:")
     print("Metadata:", doc.metadata)
     print("Content snippet:", doc.page_content[:300])
     print("-" * 40)
 ```
 
 ### Query 2: Metadata-Filtered Retrieval (Mental Domain)
 
 - **Input:** "Search for 'anxiety' but ONLY in 'mental' domain documents."
 - **Expected Behavior:** Returned chunks should have `metadata["domain"] == "mental"` and contain mentions of "anxiety" where such documents exist in the vault.
 
 Example metadata-filtered query:
 
 ```python
 from langchain_openai import OpenAIEmbeddings
 from langchain_community.vectorstores import Chroma
 
 DB_DIR = "./chroma_db"
 
 vector_db = Chroma(
     embedding_function=OpenAIEmbeddings(),
     persist_directory=DB_DIR,
     collection_name="health_core_vault",
 )
 
 results = vector_db.similarity_search(
     "anxiety",
     k=2,
     filter={"domain": "mental"},
 )
 
 for i, doc in enumerate(results, start=1):
     print(f"Result {i}:")
     print("Metadata:", doc.metadata)
     print("Content snippet:", doc.page_content[:300])
     print("-" * 40)
 ```
 
 When these tests return relevant chunks with correct `domain` metadata, the Clinical Safety Vault retrieval for Lab 2 is verified.
