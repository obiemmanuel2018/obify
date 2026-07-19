# Web Discovery And Tavily Organization

Tavily is an external search integration used by two separate Obify capabilities. Its implementation is split so topic discovery and production research no longer share one mixed provider module.

## Canonical Structure

```text
src/obify/
  integrations/
    tavily.py                 # Tavily HTTP transport and shared error
  discovery/
    contracts.py              # DiscoveryIdea, DiscoveryResult, provider protocol
    topics/
      tavily.py               # Creator-facing web topic and episode ideas
    providers/
      tavily.py               # Compatibility imports only
  research/
    providers/
      tavily.py               # Non-YouTube source discovery for research
    tavily.py                 # Compatibility imports only
```

## Product Responsibilities

`obify niche discover` operates before a channel exists. It uses public YouTube evidence to recommend a channel angle.

`obify discover web-ideas <channel>` operates after a channel exists. It uses Tavily to find wider-web episode ideas for that channel.

`TavilyResearchProvider` operates after an episode topic or selected opportunity exists. It finds non-YouTube source candidates that must still be synthesized and verified before publication.

These responsibilities are complementary rather than interchangeable.

## CLI

The canonical command is:

```powershell
obify discover web-ideas the-currency-gap `
  --prompt "cross-border money problems affecting working families"
```

Then create an episode from a selected result:

```powershell
obify discover use the-currency-gap 1 --episode hidden-transfer-costs
```

`obify discover ideas` remains a hidden compatibility alias. It prints a deprecation warning and may be removed in a future breaking release.

## Import Compatibility

New code should use:

```python
from obify.discovery.topics.tavily import TavilyTopicDiscoveryProvider
from obify.research.providers.tavily import TavilyResearchProvider
```

The old `obify.discovery.providers.tavily` and `obify.research.tavily` paths re-export the canonical classes for existing integrations. They contain no provider logic.
