from mcp.server.fastmcp import FastMCP
from qdrant_client import QdrantClient
from fastembed import TextEmbedding

mcp = FastMCP("Vector Search")

client  = QdrantClient(url="http://localhost:6333")
embed_model = TextEmbedding(model_name="BAAI/bge-small-en-v1.5")

COLLECTION_NAME = "response_collection"

@mcp.tool()
async def search_repo_knowledge(query:str) -> list:
    """
    Search stored repository documentation and content for information
    relevant to the query. Use this for conceptual questions about what
    a repo does, its architecture, or its purpose — not for live/current
    data like open issues, which should use the GitHub tools instead.
    """

    query_vector = list(embed_model.embed([query]))[0].tolist()

    # .points is used to extract the list of points from the query result
    results = client.query_points(
        collection_name = COLLECTION_NAME,
        query = query_vector,
        limit = 3,
    ).points

    # filter out weak matches — don't return results that aren't genuinely relevant
    SCORE_THRESHOLD = 0.5  # tune this based on testing; cosine similarity, higher = more similar
    relevant_results = [r for r in results if r.score >= SCORE_THRESHOLD]

    if not relevant_results:
        return [{"error": "No sufficiently relevant information found in the knowledge base for this query."}]


    output = []
    for r in relevant_results:
        output.append({
            "id": r.id,
            "score": r.score,
            "text": r.payload
        })

    return output

if __name__ == "__main__":
    mcp.run()
