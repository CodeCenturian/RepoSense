from fastembed import TextEmbedding

model = TextEmbedding(model="BAAI/bge-small-en-v1.5")
embedding = list(model.embed(["hello world", "testing fastembed"]))

print(len(embedding))
print(len(embedding[0]))

