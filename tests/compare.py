"""研发对照：VSmall 已公布的案例，不作独立盲测。"""
from pathlib import Path
import json
import os
import secrets
import tempfile
import time

from kb.api import Brain
from kb.model import warmup
from tests.acceptance import FIXTURES, PARAPHRASES, stats
from tests.holdout import CASES


def benchmark(mode):
    """用同一批标准问法和近义改写给两种真实模型测准确度和延迟。"""
    os.environ["KB_ENCODER"] = mode
    results = {"warmup":warmup()}
    with tempfile.TemporaryDirectory() as path:
        b = Brain("comparison-"+secrets.token_hex(4), Path(path))
        ids, questions = [], []
        for i,(title,body,question) in enumerate(FIXTURES):
            ids.append(b.remember(str(i),title,body)["id"])
            questions.append((i,question))
        for i,(title,body,question,other) in enumerate(CASES,len(ids)):
            ids.append(b.remember(str(i),title,body)["id"])
            questions.append((i,question))
        questions += [*PARAPHRASES, *((i,case[3]) for i,case in enumerate(CASES,len(FIXTURES)))]
        for meth in ("hybrid","rerank"):
            samples=[]
            for j,(i,q) in enumerate(questions):
                start=time.perf_counter()
                response=b.search(q,mode=meth)
                if response["degraded"]:
                    raise RuntimeError(response["degraded"])
                rank=next((k for k,row in enumerate(response["hits"],1) if row["id"]==ids[i]),0)
                samples.append((str(j),rank,(time.perf_counter()-start)*1000))
            results[meth]={"normal":stats(samples[:40]),"paraphrase":stats(samples[40:]),"all":stats(samples)}
    return results


if __name__=="__main__":
    print(json.dumps({key:benchmark(key) for key in ("small","base")}))
