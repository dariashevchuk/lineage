from pathlib import Path

from graph import Graph, Node, Relationship
from tqdm import tqdm

experiment = Path('experiment').read_text().strip()

g = Graph()  
l_bar = '{desc}: {percentage:.3f}%|'
r_bar = '| {n_fmt}/{total_fmt} [{elapsed}<{remaining}, ' '{rate_fmt}{postfix}]'
format = '{l_bar}{bar}{r_bar}'

with open(f'../../csv/kgs/{experiment}/train.txt', encoding='utf8') as f:
    data = f.readlines()
for line in tqdm(data, ncols=100, bar_format=format):
    s,p,o = line.split('\t')
    g.add_triple(Node(s), Node(o), Relationship(p))
g.finalize()
X,y = g.graph2dataset()

with open(f'../../csv/kgs/{experiment}/triples.data', 'w+') as triples_file:
    triples_file.writelines(f"{int(y[i])} {int(item[0])} {int(item[1])} {int(item[2])}\n" for i,item in enumerate(X))

with open(f'../../csv/kgs/{experiment}/rel2id.data', 'w+') as rel2id_file:
    rel2id_file.writelines(f"{rel.name} {idx}\n" for rel, idx in g.rel2id.items())