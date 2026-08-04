#https://qdrant.tech/documentation/quickstart/

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, VectorParams, PointStruct

from fastembed import TextEmbedding
import uuid


client = QdrantClient(url="http://localhost:6333")

COLLECTION_NAME = "response_collection"

embed_model = TextEmbedding(model_name="BAAI/bge-small-en-v1.5")

# create the collection if it doesn't already exist
existing_collections = client.get_collections().collections
collection_names = []
for c in existing_collections:
    collection_names.append(c.name)

if COLLECTION_NAME not in collection_names:
    client.create_collection(
        collection_name=COLLECTION_NAME,
        vectors_config=VectorParams(size=384, distance=Distance.COSINE)
    )
    print(f"Collection '{COLLECTION_NAME}' created successfully.")

# chunking
def chunk_text(text, chunk_size = 500, overlap = 50):
    """
    Splits the input text into chunks of specified size with a specified overlap.

    Args:
        text (str): The input text to be chunked.
        chunk_size (int): The maximum size of each chunk.
        overlap (int): The number of overlapping characters between consecutive chunks.

    Returns:
        list: A list of text chunks.
    """
    chunks = []
    start = 0
    while start < len(text):
        end = min(start + chunk_size, len(text))
        chunks.append(text[start:end])
        start += chunk_size - overlap
    return chunks

def ingest_text(text,source_name):

    """
    Ingests the input text into the Qdrant collection after chunking it.

    Args:
        text (str): The input text to be ingested.
        source_name (str): The name of the source from which the text is derived.

    Returns:
        None
    """
    chunks = chunk_text(text)
    if(len(chunks) == 0):
        print("No chunks to ingest.")
        return

    vectors = list(embed_model.embed(chunks))

    points = []
    for i in range(len(chunks)):
        point = PointStruct(
            id = str(uuid.uuid4()),
            vector = vectors[i].tolist(),
            payload = {
                "source": source_name,
                "chunk": chunks[i]
            }
        )
        points.append(point)

    client.upsert(collection_name=COLLECTION_NAME, points=points)
    print(f"Ingested {len(chunks)} chunks from source '{source_name}' into collection '{COLLECTION_NAME}'.")



if __name__ == "__main__":
    sample_text = """
    RepoSense is an AI-powered codebase intelligence agent that helps developers
    understand unfamiliar GitHub repositories. It uses MCP servers to fetch repo
    data, LangGraph to orchestrate multiple reasoning agents, and Qdrant to store
    embeddings for semantic search over code and documentation.
    """
    ingest_text(sample_text, "sample_text")



##Serialization Note:

# embed_model.embed(chunks) doesn't return plain Python lists — it returns NumPy arrays. So each vectors[i] is a numpy.ndarray, not a regular list.

# Qdrant's PointStruct expects the vector field to be a plain Python list of floats (or something JSON-serializable), because under the hood it eventually gets sent to Qdrant as JSON over HTTP/gRPC. NumPy arrays aren't natively JSON-serializable — if you passed vectors[i] directly without .tolist(), you'd get a serialization error when client.upsert() tries to send it.

# .tolist() converts the NumPy array into a plain Python list — [0.023, -0.041, 0.109, ...] — which is what Qdrant's client actually expects.