"""Quick loop: ingest + extract + evaluate a random train sample (for prompt/fusion tuning)."""
import random, sys, warnings
warnings.filterwarnings("ignore")
sys.path.insert(0, __file__.rsplit("scripts", 1)[0])
from concurrent.futures import ProcessPoolExecutor
from elsinore import ingest, extract, config, evaluate

if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 24
    ids = sorted(p.stem for p in config.TRAIN_DIR.glob("*.pdf"))
    random.seed(1)
    sample = random.sample(ids, n)
    todo = [str(config.TRAIN_DIR / f"{i}.pdf") for i in sample if not ingest.cache_path(i).exists()]
    with ProcessPoolExecutor(3) as ex:
        list(ex.map(ingest._work, todo))
    extract.extract_all(sample, workers=8)
    evaluate.eval_extraction(show_errors=10)
