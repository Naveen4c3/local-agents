
flowchart TD
    U[User] --> J[Jan / LLM]
    J --> P[Tool Gate Proxy]

    P --> W[Wikipedia]
    P --> S[Web Search]
    P --> F[File Tools]

    W --> C[Retrieved Context]
    S --> C
    F --> C

    C --> L[LLM Synthesis]
    L --> A[Final Answer]

    style J fill:#315b80,color:#fff
    style P fill:#795b36,color:#fff
    style L fill:#356b50,color:#fff
