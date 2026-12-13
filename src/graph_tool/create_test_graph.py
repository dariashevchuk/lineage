from pathlib import Path

from graph import Graph, Node, Relationship
from tqdm import tqdm

g = Graph()  
experiment = Path('experiment').read_text().strip()
l_bar = '{desc}: {percentage:.3f}%|'
r_bar = '| {n_fmt}/{total_fmt} [{elapsed}<{remaining}, ' '{rate_fmt}{postfix}]'
format = '{l_bar}{bar}{r_bar}'

with open(f'../../csv/kgs/{experiment}/test.txt', encoding='utf8') as f:
    data = f.readlines()
for line in tqdm(data, ncols=100, bar_format=format):
    s,p,o = line.split('\t')
    g.add_triple(Node(s), Node(o), Relationship(p))
    
with open(f'../../csv/kgs/{experiment}/test_gold.txt', encoding='utf8') as f:
    data = f.readlines()
for line in tqdm(data, ncols=100, bar_format=format):
    s,p,o = line.split('\t')
    g.add_triple(Node(s), Node(o), Relationship(p))
g.finalize()

rel2id = {}
with open(f'../../csv/kgs/{experiment}/rel2id.data') as rel2id_file:
    for line in rel2id_file:
        rel, idx = line.split()
        rel2id[Relationship(rel)] = int(idx)
g.rel2id = rel2id

X,y = g.graph2dataset(negatives = False)

with open(f'../../csv/kgs/{experiment}/triples.data.inductive', 'w+') as triples_file:
    triples_file.writelines(f"{int(y[i])} {int(item[0])} {int(item[1])} {int(item[2])}\n" for i,item in enumerate(X))

X,y = g.graph2testset()

with open(f'../../csv/kgs/{experiment}/test.triples.data', 'w+') as triples_file:
    triples_file.writelines(f"{int(y[i])} {int(item[0])} {int(item[1])} {int(item[2])}\n" for i,item in enumerate(X))