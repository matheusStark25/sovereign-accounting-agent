"""Busca na legislação (RAG): leis do planalto.gov.br, busca híbrida (BM25 + vetores) e respostas com a fonte citada.

Peças, na ordem do caminho de um texto de lei até a resposta:

- ``planalto``: lê a página da lei e tira o texto revogado e as notas de alteração;
- ``corpus``: guarda as leis extraídas no repositório (``corpus/*.json``) e as atualiza a partir do planalto.gov.br;
- ``divisao``: divide cada artigo em trechos, com a citação exata ("CLT, art. 477, §§ 6º a 8º") e o link;
- ``modelos`` e ``embeddings``: os modelos locais em ONNX (embeddings e reclassificação), fixados por SHA-256;
- ``indice``: o índice num arquivo SQLite, com FTS5 (BM25) e sqlite-vec (vetores);
- ``busca``: a busca híbrida (fusão RRF e reclassificação), usada pela ferramenta ``consultar_legislacao``;
- ``avaliacao``: perguntas com o artigo esperado, recall@k, MRR e latência.
"""
