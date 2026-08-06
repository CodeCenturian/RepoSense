from qdrant_client import QdrantClient
from fastembed import TextEmbedding

client = QdrantClient(url="http://localhost:6333")
embed_model = TextEmbedding(model_name="BAAI/bge-small-en-v1.5")

query = "how does the order book handle price-time priority matching"

query_vector = list(embed_model.embed([query]))[0].tolist()  # Convert the NumPy array to a plain Python list

results = client.query_points(
    collection_name="response_collection",
    query=query_vector,
    limit=5,
).points

for r in results:
    print(f"ID: {r.id}, Score: {r.score}, Payload: {r.payload}")
    print("------------")

