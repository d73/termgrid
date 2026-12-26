"""Inspector presence from a complete, authenticated pane registration snapshot.

Call on the TermGrid event loop with the current AppState. The snapshot must
belong to this mount and map (pane ID, session generation) to a frozenset of
stable connected agent IDs. An explicit empty set means verified offline or
non-agent. Missing evidence is unknown. Never infer presence from PTY status.
"""


def connected_counts(state, registrations=None):
    """Return workspace ID -> distinct connected agents or None."""
    if state.layout is None:
        return {}
    counts = {}
    for space in state.layout.config.workspaces:
        key = space["id"]
        counts[key] = None
        layout = space.get("layout")
        if not layout or registrations is None:
            continue
        agents = set()
        for pane_id in layout:
            pane = state.panes.get(pane_id)
            if pane is None:
                break
            identities = registrations.get((pane_id, pane.session_generation))
            if not isinstance(identities, frozenset) or any(
                not isinstance(uid, str) or not uid.strip() for uid in identities
            ):
                break
            agents.update(identities)
        else:
            counts[key] = len(agents)
    return counts
