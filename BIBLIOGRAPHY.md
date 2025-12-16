# Bibliography

Resources referenced during development.

---

## Papers

### Raft Consensus
- **In Search of an Understandable Consensus Algorithm**
  - Diego Ongaro and John Ousterhout (2014)
  - https://raft.github.io/raft.pdf
  - The canonical Raft paper - clear explanation of leader election, log replication, and safety

- **Consensus: Bridging Theory and Practice** (PhD Dissertation)
  - Diego Ongaro (2014)
  - https://web.stanford.edu/~ouster/cgi-bin/papers/OngaroPhD.pdf
  - Extended version with membership changes, log compaction, and correctness proofs

### Vector Indexing

- **Efficient and robust approximate nearest neighbor search using Hierarchical Navigable Small World graphs**
  - Yu. A. Malkov and D. A. Yashunin (2018)
  - https://arxiv.org/abs/1603.09320
  - HNSW algorithm - multi-layer graph structure for approximate search

- **Product quantization for nearest neighbor search**
  - Hervé Jégou, Matthijs Douze, and Cordelia Schmid (2011)
  - https://hal.inria.fr/inria-00514462/document
  - Foundation for IVF and product quantization techniques

---

## Blog Posts & Tutorials

### Raft
- **The Raft Consensus Algorithm** (raft.github.io)
  - https://raft.github.io/
  - Interactive visualization of Raft protocol

- **Implementing Raft** (eli.thegreenplace.net)
  - https://eli.thegreenplace.net/2020/implementing-raft-part-0-introduction/
  - Practical guide to building Raft from scratch

### Vector Search
- **Understanding HNSW** (pinecone.io)
  - https://www.pinecone.io/learn/series/faiss/hnsw/
  - Visual explanation of HNSW's multi-layer structure

- **Vector Indexing Algorithms** (weaviate.io)
  - https://weaviate.io/blog/vector-library-vs-vector-database
  - Comparison of indexing approaches (Flat, IVF, HNSW, PQ)

- **ANN Benchmarks**
  - http://ann-benchmarks.com/
  - Performance comparison of different ANN algorithms

### Distributed Systems
- **Designing Data-Intensive Applications** (Martin Kleppmann)
  - Chapter 9: Consistency and Consensus
  - Excellent overview of distributed consensus problems

- **Jepsen: On the Perils of Network Partitions**
  - https://jepsen.io/
  - Testing distributed systems for correctness under failures

---

## Code References

### Raft Implementations
- **etcd/raft** (Go)
  - https://github.com/etcd-io/etcd/tree/main/raft
  - Production-grade Raft used by Kubernetes

- **HashiCorp Consul** (Go)
  - https://github.com/hashicorp/consul
  - Raft usage in service mesh

- **PySyncObj** (Python)
  - https://github.com/bakwc/PySyncObj
  - Python Raft library (used for reference, not in production)

### Vector Search
- **FAISS** (Meta AI)
  - https://github.com/facebookresearch/faiss
  - Reference for IVF and HNSW implementations

- **hnswlib** (nmslib)
  - https://github.com/nmslib/hnswlib
  - Efficient C++ HNSW implementation

---

## Related Projects

- **Milvus** - Open-source vector database
  - https://milvus.io/
  - Production-grade vector DB with GPU acceleration

- **Weaviate** - Vector search engine
  - https://weaviate.io/
  - GraphQL API, modular architecture

- **Qdrant** - Vector similarity search engine
  - https://qdrant.tech/
  - Rust-based, high performance
