import os
from dotenv import load_dotenv
from langchain_google_genai import GoogleGenerativeAIEmbeddings
from langchain_community.document_loaders import PyPDFLoader, TextLoader, CSVLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_community.vectorstores import Chroma

load_dotenv()


def ingest_all_data():
    # Use a Gemini embedding model that is available to this API key
    embeddings = GoogleGenerativeAIEmbeddings(model="models/gemini-embedding-001")
    documents = []

    for file in os.listdir("./Initial_Data"):
        path = f"./Initial_Data/{file}"
        if file.endswith(".pdf"):
            loader = PyPDFLoader(path)
        elif file.endswith(".csv"):
            loader = CSVLoader(path)
        else:
            loader = TextLoader(path)
        documents.extend(loader.load())

    # Semantic Chunking
    splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=100)
    chunks = splitter.split_documents(documents)

    # Rebuild Vault
    Chroma.from_documents(
        documents=chunks,
        embedding=embeddings,
        persist_directory="./chroma_db",
        collection_name="health_core_vault",
    )
    print("Clinical Safety Vault synchronized with CDC/WHO data.")


if __name__ == "__main__":
    ingest_all_data()
