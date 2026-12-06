"""Helpers the graph tests share: making graphs and pasting into them."""

from document.graph import Graph, load_fragment


def make(*type_keys):
    graph = Graph()
    return graph, [graph.add_node(key, 0, 0).id for key in type_keys]


def pasted(graph: Graph, source: Graph, ids, x=0, y=0) -> list:
    piece = load_fragment(source.fragment(ids))
    return [graph.nodes[i] for i in graph.paste(piece, x, y)]
