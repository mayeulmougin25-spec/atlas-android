"""Entraînement (fine-tuning LoRA) d'un modèle de Dark Atlas sur tes exemples gardés.

Ce script est autonome (il n'importe rien d'Atlas) : Atlas le lance sur un PC avec une carte
NVIDIA, et le notebook Google Colab en contient une copie.

Étapes :
  1. charge le modèle de base en 4 bits (QLoRA) sur la carte graphique ;
  2. apprend sur les exemples (question -> réponse idéale) jusqu'à la fin du temps donné,
     ou après quelques passages sur les exemples (au-delà, il apprendrait par cœur) ;
  3. enregistre ce qu'il a appris, puis le fusionne avec le modèle de base (dossier « fusion »).

La progression est écrite dans --progress (JSON). Créer le fichier --stop arrête proprement
l'entraînement : ce qui a déjà été appris est gardé.
"""

import argparse
import json
import os
import time
from pathlib import Path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True, help="modèle de base sur Hugging Face")
    ap.add_argument("--data", required=True, help="exemples (JSONL : {\"messages\": [...]})")
    ap.add_argument("--out", required=True, help="dossier de sortie")
    ap.add_argument("--minutes", type=float, default=60)
    ap.add_argument("--epochs", type=float, default=3)
    ap.add_argument("--system", default="")
    ap.add_argument("--max-len", type=int, default=1024)
    ap.add_argument("--progress", default="")
    ap.add_argument("--stop", default="")
    ap.add_argument("--cpu-test", action="store_true", help="petit essai sans carte graphique")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()

    def progress(**kw):
        print(json.dumps(kw, ensure_ascii=False), flush=True)
        if a.progress:
            tmp = Path(a.progress + ".tmp")
            tmp.write_text(json.dumps({**kw, "temps": round(time.time() - t0)}, ensure_ascii=False),
                           encoding="utf-8")
            os.replace(tmp, a.progress)

    try:
        _entrainer(a, out, t0, progress)
    except Exception as e:
        progress(phase="erreur", message=f"{type(e).__name__} : {str(e)[:400]}")
        raise


def _entrainer(a, out: Path, t0: float, progress):
    import torch
    from peft import LoraConfig, PeftModel, get_peft_model, prepare_model_for_kbit_training
    from transformers import (AutoModelForCausalLM, AutoTokenizer, Trainer, TrainerCallback,
                              TrainingArguments)

    gpu = torch.cuda.is_available() and not a.cpu_test
    if not gpu and not a.cpu_test:
        raise RuntimeError("aucune carte graphique NVIDIA (CUDA) n'est disponible")
    bf16 = gpu and torch.cuda.is_bf16_supported()
    dtype = torch.bfloat16 if bf16 else (torch.float16 if gpu else torch.float32)

    progress(phase="chargement", message="Téléchargement et chargement du modèle de base…")
    tok = AutoTokenizer.from_pretrained(a.base)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token

    # --- Les exemples : seule la réponse est apprise (pas la question) ---
    systeme = [{"role": "system", "content": a.system}] if a.system else []
    donnees = []
    for ligne in Path(a.data).read_text(encoding="utf-8").splitlines():
        if not ligne.strip():
            continue
        msgs = json.loads(ligne)["messages"]
        debut = tok.apply_chat_template(systeme + msgs[:-1], tokenize=False, add_generation_prompt=True)
        complet = tok.apply_chat_template(systeme + msgs, tokenize=False)
        ids_debut = tok(debut, add_special_tokens=False)["input_ids"]
        ids = tok(complet, add_special_tokens=False)["input_ids"][:a.max_len]
        if ids[:len(ids_debut)] == ids_debut:
            labels = [-100] * len(ids_debut) + ids[len(ids_debut):]
        else:
            labels = list(ids)
        labels = labels[:len(ids)]
        if any(x != -100 for x in labels):
            donnees.append({"input_ids": ids, "labels": labels})
    if not donnees:
        raise RuntimeError("aucun exemple utilisable")

    def assembler(lot):
        n = max(len(x["input_ids"]) for x in lot)
        pad = tok.pad_token_id
        return {
            "input_ids": torch.tensor([x["input_ids"] + [pad] * (n - len(x["input_ids"])) for x in lot]),
            "labels": torch.tensor([x["labels"] + [-100] * (n - len(x["labels"])) for x in lot]),
            "attention_mask": torch.tensor([[1] * len(x["input_ids"]) + [0] * (n - len(x["input_ids"]))
                                            for x in lot]),
        }

    # --- Le modèle : 4 bits sur la carte graphique + petites couches LoRA à entraîner ---
    if gpu:
        from transformers import BitsAndBytesConfig
        model = AutoModelForCausalLM.from_pretrained(
            a.base, device_map={"": 0}, dtype=dtype,
            quantization_config=BitsAndBytesConfig(
                load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_use_double_quant=True,
                bnb_4bit_compute_dtype=dtype))
        model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=True)
    else:
        model = AutoModelForCausalLM.from_pretrained(a.base, dtype=dtype)
    cibles = [n for n in ("q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj")
              if any(m.endswith(n) for m, _ in model.named_modules())]
    model = get_peft_model(model, LoraConfig(r=16, lora_alpha=32, lora_dropout=0.05,
                                             target_modules=cibles or "all-linear", task_type="CAUSAL_LM"))

    limite = t0 + a.minutes * 60
    etat = {"perte": None}

    class Suivi(TrainerCallback):
        def on_log(self, args, state, control, logs=None, **kw):
            if logs and "loss" in logs:
                etat["perte"] = round(float(logs["loss"]), 4)

        def on_step_end(self, args, state, control, **kw):
            arret = bool(a.stop and Path(a.stop).exists())
            if arret or time.time() > limite:
                control.should_training_stop = True
            progress(phase="entrainement", etape=state.global_step, total=state.max_steps,
                     perte=etat["perte"], fin_prevue=limite,
                     message="Arrêt demandé…" if arret else "Entraînement en cours")

    pas_par_epoque = max(1, len(donnees) // 4)
    args = TrainingArguments(
        output_dir=str(out / "travail"), per_device_train_batch_size=1, gradient_accumulation_steps=4,
        num_train_epochs=a.epochs, learning_rate=2e-4, lr_scheduler_type="cosine",
        warmup_steps=max(1, int(pas_par_epoque * a.epochs * 0.05)), logging_steps=1,
        save_strategy="no", report_to=[], remove_unused_columns=False,
        bf16=bf16, fp16=gpu and not bf16, use_cpu=not gpu,
        optim="paged_adamw_8bit" if gpu else "adamw_torch",
        gradient_checkpointing=gpu)
    Trainer(model=model, args=args, train_dataset=donnees, data_collator=assembler,
            callbacks=[Suivi()]).train()

    adaptateur = out / "adaptateur"
    model.save_pretrained(adaptateur)
    del model
    if gpu:
        torch.cuda.empty_cache()

    # --- Fusion : un modèle complet, prêt à être importé dans Ollama ---
    progress(phase="fusion", message="Fusion avec le modèle de base (quelques minutes)…")
    base = AutoModelForCausalLM.from_pretrained(a.base, dtype=torch.float16 if gpu else torch.float32,
                                                low_cpu_mem_usage=True)
    fusion = PeftModel.from_pretrained(base, str(adaptateur)).merge_and_unload()
    fusion.save_pretrained(out / "fusion", safe_serialization=True)
    tok.save_pretrained(out / "fusion")
    progress(phase="fini", message="Entraînement terminé", perte=etat["perte"])


if __name__ == "__main__":
    main()
