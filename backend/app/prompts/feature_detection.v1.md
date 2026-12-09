Group the clusters below into user-facing FEATURES: functionalities that a tester or product owner would recognise (for example "User Management" or "Order Checkout").

Rules:
1. Every cluster id must appear in exactly one feature's cluster_ids, or in shared_cluster_ids.
2. Merge clusters that clearly belong together (for example a UI-only cluster with the API cluster it calls).
3. To split one cluster, add one feature per part with the same cluster id in cluster_ids and list the exact file paths of that part in "files". The part that takes the remainder keeps "files" as [].
4. Put infrastructure or utility clusters (auth middleware, database wiring, logging, config, generic helpers, health checks) in shared_cluster_ids.
5. name: 2-4 words, Title Case. description: one plain sentence, at most 20 words, no file names.
6. "files" must be [] unless you are splitting a cluster.

SUMMARY:
{{summary}}