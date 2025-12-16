# Bibliography

Resources referenced during development.

---

## Papers

| Title | Authors | Year | Link | Notes |
|-------|---------|------|------|-------|
| In Search of an Understandable Consensus Algorithm | Diego Ongaro, John Ousterhout | 2014 | [PDF](https://raft.github.io/raft.pdf) | Canonical Raft paper - leader election, log replication |
| Consensus: Bridging Theory and Practice (PhD Dissertation) | Diego Ongaro | 2014 | [PDF](https://web.stanford.edu/~ouster/cgi-bin/papers/OngaroPhD.pdf) | Extended version with membership changes, log compaction |
| Efficient and robust approximate nearest neighbor search using HNSW | Yu. A. Malkov, D. A. Yashunin | 2018 | [arXiv](https://arxiv.org/abs/1603.09320) | HNSW algorithm - multi-layer graph structure |
| Product quantization for nearest neighbor search | Hervé Jégou, Matthijs Douze, Cordelia Schmid | 2011 | [PDF](https://hal.inria.fr/inria-00514462/document) | Foundation for IVF and product quantization |

---

## Blog Posts & Tutorials

| Title | Source | Link | Description |
|-------|--------|------|-------------|
| The Raft Consensus Algorithm | raft.github.io | [Link](https://raft.github.io/) | Interactive visualization of Raft protocol |
| Implementing Raft | eli.thegreenplace.net | [Link](https://eli.thegreenplace.net/2020/implementing-raft-part-0-introduction/) | Practical guide to building Raft from scratch |
| Understanding HNSW | Pinecone | [Link](https://www.pinecone.io/learn/series/faiss/hnsw/) | Visual explanation of HNSW's multi-layer structure |
| Vector Indexing Algorithms | Weaviate | [Link](https://weaviate.io/blog/vector-library-vs-vector-database) | Comparison of indexing approaches |
| ANN Benchmarks | ann-benchmarks.com | [Link](http://ann-benchmarks.com/) | Performance comparison of ANN algorithms |
| Jepsen: On the Perils of Network Partitions | Jepsen | [Link](https://jepsen.io/) | Testing distributed systems for correctness |

---

## Code References

| Project | Language | Link | Usage |
|---------|----------|------|-------|
| etcd/raft | Go | [GitHub](https://github.com/etcd-io/etcd/tree/main/raft) | Production Raft used by Kubernetes |
| HashiCorp Consul | Go | [GitHub](https://github.com/hashicorp/consul) | Raft in service mesh |
| PySyncObj | Python | [GitHub](https://github.com/bakwc/PySyncObj) | Python Raft library (reference only) |
| FAISS | C++/Python | [GitHub](https://github.com/facebookresearch/faiss) | Reference for IVF and HNSW |
| hnswlib | C++ | [GitHub](https://github.com/nmslib/hnswlib) | Efficient HNSW implementation |

---

## Related Projects

| Project | Description | Link |
|---------|-------------|------|
| Pinecone | Managed vector database service | [Link](https://www.pinecone.io/) |
| Milvus | Open-source vector database with GPU acceleration | [Link](https://milvus.io/) |
| Weaviate | Vector search engine with GraphQL API | [Link](https://weaviate.io/) |
| Qdrant | Rust-based vector similarity search engine | [Link](https://qdrant.tech/) |
