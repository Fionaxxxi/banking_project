"""Each immutable version owns its lexical directory and vector collection."""
import os
import json
from pathlib import Path
from functools import lru_cache
from pymilvus import connections,utility,Collection,CollectionSchema,FieldSchema,DataType
from agent.knowledge.catalog import digest,canonical


def root():
    return Path(os.getenv('KNOWLEDGE_INDEX_DIR',str(Path(os.getenv('RETRIEVAL_DOCUMENTS_DIR','/app/data/processed/documents')).parent/'knowledge-indexes')))


def version_directory(vid,manifest=''):
    return root()/digest(vid.encode())/(digest(manifest.encode()) if manifest else '')


def connect():
    connections.connect('knowledge',host=os.getenv('MILVUS_HOST','localhost'),port=os.getenv('MILVUS_PORT','19530'))


@lru_cache(maxsize=4)
def _verify_assets(model_root,manifest_data,signature):
    data=json.loads(manifest_data);model=Path(model_root).resolve()
    for filename,expected in data['files'].items():
        path=(model/filename).resolve()
        if model not in path.parents or digest(path.read_bytes())!=expected:raise ValueError('embedding_asset_mismatch')
    return digest(canonical(data))


def embedding_fingerprint():
    model=Path(os.environ['LOCAL_EMBEDDING_MODEL_PATH']).resolve()
    manifest=Path(os.getenv('KNOWLEDGE_EMBEDDING_MANIFEST','/app/datasets/finance_en_v1/repairs/native_preservation_v2/model_assets.json')).read_text()
    files=json.loads(manifest)['files']
    signature=tuple((name,(model/name).stat().st_mtime_ns,(model/name).stat().st_size) for name in sorted(files))
    return _verify_assets(str(model),manifest,signature)


def build(source,projection,vectors):
    from retrieval.bm25_index import BM25Index
    vid=source['version_id'];dimension=len(vectors[0])
    source['embedding_fingerprint']=embedding_fingerprint()
    if any(len(v)!=dimension for v in vectors):raise ValueError('embedding_dimension_mismatch')
    name='kv_'+digest((vid+source['manifest_id']).encode())[:40]
    connect()
    if utility.has_collection(name,using='knowledge'):
        utility.drop_collection(name,using='knowledge')
    fields=[FieldSchema(name='id',dtype=DataType.INT64,is_primary=True,auto_id=True),FieldSchema(name='embedding',dtype=DataType.FLOAT_VECTOR,dim=dimension)]
    for field in ('tenant_id','knowledge_base_id','owner_user_id','source_scope','document_id','document_version_id','manifest_id','chunk_id'):
        fields.append(FieldSchema(name=field,dtype=DataType.VARCHAR,max_length=256))
    fields.append(FieldSchema(name='chunk_index',dtype=DataType.INT32))
    collection=Collection(name,CollectionSchema(fields),using='knowledge')
    collection.create_index('embedding',{'metric_type':'IP','index_type':'HNSW','params':{'M':16,'efConstruction':200}})
    n=len(vectors)
    data=[vectors]+[[source[k]]*n for k in ('tenant_id','knowledge_base_id','owner_user_id','source_scope','document_id','document_version_id','manifest_id')]
    data += [[c['chunk_id'] for c in projection['chunks']],[c['index'] for c in projection['chunks']]]
    collection.insert(data);collection.flush();collection.load()
    directory=version_directory(vid,source['manifest_id']);directory.mkdir(parents=True,exist_ok=True)
    # The version-local directory contains only this one authorised projection.
    (directory/(source['document_id']+'.json')).write_bytes(canonical(projection))
    lexical=BM25Index();lexical.build_from_documents(str(directory));lexical.save(str(directory/'bm25.pkl'))
    return name,dimension


def search(source,version,projection,query,mode,top_k):
    from retrieval.bm25_index import BM25Index
    from pipeline.embedder import embed_texts
    chunks={c['index']:c for c in projection['chunks']};rankings=[]
    if mode in {'bm25','hybrid'}:
        bm25=BM25Index.load_from_file(str(version_directory(version['version_id'],source['manifest_id'])/'bm25.pkl'))
        rankings.append([r['chunk_index'] for r in bm25.search(query,max(20,top_k*4))])
    if mode in {'vector','hybrid'}:
        vectors=embed_texts([query]);connect()
        collection=Collection(version['collection_name'],using='knowledge')
        dimension=next(f.params['dim'] for f in collection.schema.fields if f.name=='embedding')
        if dimension!=version['dimension'] or len(vectors[0])!=dimension:raise ValueError('embedding_dimension_mismatch')
        if version['embedding_model']!=os.getenv('LOCAL_EMBEDDING_MODEL_PATH',''):raise ValueError('embedding_model_mismatch')
        if version['embedding_fingerprint']!=embedding_fingerprint():raise ValueError('embedding_model_mismatch')
        collection.load()
        expr=' and '.join(f'{key} == {json.dumps(source[key])}' for key in ('tenant_id','knowledge_base_id','owner_user_id','source_scope','document_id','document_version_id','manifest_id'))
        hits=collection.search(vectors,'embedding',{'metric_type':'IP','params':{'ef':64}},limit=max(20,top_k*4),expr=expr,output_fields=['chunk_index','document_version_id'])
        rankings.append([h.entity.get('chunk_index') for h in hits[0]])
    scores={}
    for ranking in rankings:
        for rank,idx in enumerate(ranking):scores[idx]=scores.get(idx,0)+1/(60+rank)
    return [dict(chunks[idx],score=min(1.0,score*30)) for idx,score in sorted(scores.items(),key=lambda pair:pair[1],reverse=True)[:top_k] if idx in chunks]


def cleanup(vid,collection_name,manifest_id=''):
    import shutil
    directory=version_directory(vid,manifest_id).resolve()
    if root().resolve() not in directory.parents:raise ValueError('invalid cleanup namespace')
    if collection_name and collection_name.startswith('kv_'):
        connect()
        if utility.has_collection(collection_name,using='knowledge'):utility.drop_collection(collection_name,using='knowledge')
    if directory.exists():shutil.rmtree(directory)
