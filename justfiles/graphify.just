[doc("Fail if Graphify is missing or the target's graph cannot be queried.")]
[private]
graphify-check target=".":
    @ai-review-ci graphify-check --target {{quote(target)}}

[doc("Install Graphify if needed and build the target worktree's private graph.")]
[private]
graphify-setup target=".":
    @ai-review-ci graphify-setup --target {{quote(target)}}

[doc("Update the graph from the target's files, including uncommitted edits.")]
[private]
graphify-refresh target=".":
    @ai-review-ci graphify-refresh --target {{quote(target)}}
