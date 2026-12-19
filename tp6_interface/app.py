import math
import random
import re
import time
from collections import Counter
from itertools import islice

import matplotlib.pyplot as plt
import numpy as np
import streamlit as st
import torch
import torch.nn as nn
import torch.nn.functional as F

st.set_page_config(page_title="TP 6–8 | IA générative", page_icon="🧠", layout="wide")
st.title("Travaux pratiques 6, 7 et 8 — IA générative")
st.caption("BPE et Word2Vec · mini-Transformer · génération avec GPT-2. Les modèles se téléchargent uniquement quand tu lances leur expérience.")

@st.cache_resource(show_spinner="Téléchargement de text8…")
def get_text8():
    import gensim.downloader as api
    return api.load("text8")

@st.cache_data(show_spinner="Téléchargement du corpus Shakespeare…")
def get_shakespeare():
    from urllib.request import urlopen
    url = "https://raw.githubusercontent.com/karpathy/char-rnn/master/data/tinyshakespeare/input.txt"
    return urlopen(url, timeout=30).read().decode("utf-8")

@st.cache_data(show_spinner=False)
def calculate_bigram_ppl(_words, word_limit, vocab_size):
    data = list(islice(_words, word_limit))
    split = int(len(data) * .9)
    raw_train, raw_test = data[:split], data[split:]
    common = {w for w, _ in Counter(raw_train).most_common(vocab_size)}
    train = [w if w in common else "<unk>" for w in raw_train]
    test = [w if w in common else "<unk>" for w in raw_test]
    V = len(set(train))
    uni = Counter(train[:-1])
    bi = Counter(zip(train[:-1], train[1:]))
    result = {}
    for k in (1., .1, .01):
        log_sum = sum(math.log((bi[(a, b)] + k) / (uni[a] + k * V)) for a, b in zip(test[:-1], test[1:]))
        result[k] = math.exp(-log_sum / max(1, len(test) - 1))
    return result, V

def learn_bpe(words, n_merges=8):
    vocab = Counter({" ".join(w) + " </w>": f for w, f in Counter(words).items()})
    merges = []
    for _ in range(n_merges):
        pairs = Counter()
        for word, freq in vocab.items():
            s = word.split()
            for pair in zip(s, s[1:]):
                pairs[pair] += freq
        if not pairs:
            break
        best = max(pairs, key=pairs.get)
        merges.append(best)
        pattern = re.compile(r"(?<!\S)" + re.escape(" ".join(best)) + r"(?!\S)")
        vocab = Counter({pattern.sub("".join(best), w): f for w, f in vocab.items()})
    return merges

def bpe_encode(word, merges):
    symbols = list(word) + ["</w>"]
    for a, b in merges:
        i = 0
        while i < len(symbols) - 1:
            if symbols[i:i+2] == [a, b]:
                symbols[i:i+2] = [a+b]
            else:
                i += 1
    return symbols

@st.cache_resource(show_spinner="Entraînement de Word2Vec…")
def train_word2vec(sample_count, epochs):
    from gensim.models import Word2Vec
    sentences = list(islice(get_text8(), sample_count))
    configs = {
        "Skip-gram, fenêtre 5": {"sg": 1, "window": 5},
        "CBOW, fenêtre 5": {"sg": 0, "window": 5},
        "Skip-gram, fenêtre 2": {"sg": 1, "window": 2},
        "Skip-gram, fenêtre 10": {"sg": 1, "window": 10},
    }
    return {name: Word2Vec(sentences, vector_size=100, min_count=5, negative=5, epochs=epochs, workers=4, seed=0, **kw).wv for name, kw in configs.items()}

def attention(q, k, v, causal=False, scale=True):
    scores = q @ k.transpose(-2, -1)
    if scale:
        scores = scores / math.sqrt(q.size(-1))
    if causal:
        mask = torch.tril(torch.ones(scores.shape[-2:], device=scores.device, dtype=torch.bool))
        scores = scores.masked_fill(~mask, float("-inf"))
    weights = F.softmax(scores, dim=-1)
    return weights @ v, weights

def sinusoidal_pe(n, d):
    pos = torch.arange(n).unsqueeze(1).float()
    i = torch.arange(0, d, 2).float()
    div = torch.exp(-math.log(10000.) * i / d)
    pe = torch.zeros(n, d)
    pe[:, 0::2] = torch.sin(pos * div)
    pe[:, 1::2] = torch.cos(pos * div)
    return pe

class TinyCharGPT(nn.Module):
    def __init__(self, vocab_size, block_size=64, d_model=64, heads=4, layers=2):
        super().__init__()
        self.block_size = block_size
        self.tok = nn.Embedding(vocab_size, d_model)
        self.pos = nn.Embedding(block_size, d_model)
        layer = nn.TransformerEncoderLayer(d_model=d_model, nhead=heads, dim_feedforward=4*d_model, batch_first=True, norm_first=True)
        self.blocks = nn.TransformerEncoder(layer, num_layers=layers)
        self.norm = nn.LayerNorm(d_model)
        self.head = nn.Linear(d_model, vocab_size)
    def forward(self, x):
        _, t = x.shape
        mask = torch.triu(torch.full((t,t), float("-inf"), device=x.device), diagonal=1)
        h = self.tok(x) + self.pos(torch.arange(t, device=x.device))
        return self.head(self.norm(self.blocks(h, mask=mask)))

@st.cache_resource(show_spinner="Chargement de GPT-2 (124 M paramètres)…")
def load_gpt2():
    from transformers import AutoTokenizer, AutoModelForCausalLM
    device = "cuda" if torch.cuda.is_available() else "cpu"
    tokenizer = AutoTokenizer.from_pretrained("gpt2")
    model = AutoModelForCausalLM.from_pretrained("gpt2").to(device).eval()
    return tokenizer, model, device

tp6, tp7, tp8 = st.tabs(["TP 6 · Tokens et vecteurs", "TP 7 · Mini-Transformer", "TP 8 · GPT-2 et décodage"])

with tp6:
    st.header("TP 6 — Tokenisation BPE, bigrammes et Word2Vec")
    bpe_tab, ppl_tab, w2v_tab = st.tabs(["BPE", "Bigrammes & perplexité", "Word2Vec"])
    with bpe_tab:
        st.subheader("BPE depuis zéro")
        toy = {"low": 5, "lower": 2, "newest": 6, "widest": 3}
        merges = learn_bpe(list(w for w, f in toy.items() for _ in range(f)), 8)
        st.write("Fusions apprises sur le mini-vocabulaire du TP :", ["".join(p) for p in merges])
        word = st.text_input("Mot à segmenter", "lowest", key="bpe_word")
        st.code("  ".join(bpe_encode(word, merges)))
        st.markdown("BPE fusionne progressivement les paires adjacentes les plus fréquentes. Les fusions dépendent du corpus : un mot rare peut être représenté par plusieurs sous-mots.")
        hf_size = st.select_slider("Taille du vocabulaire du tokeniseur Hugging Face", [500, 2000, 10000], value=2000, key="vocab_size_bpe")
        if st.button("Entraîner le tokeniseur Hugging Face sur text8", key="hf_bpe"):
            from tokenizers import Tokenizer
            from tokenizers.models import BPE
            from tokenizers.trainers import BpeTrainer
            from tokenizers.pre_tokenizers import Whitespace
            corpus = (" ".join(s) for s in islice(get_text8(), 300))
            tokenizer = Tokenizer(BPE(unk_token="[UNK]")); tokenizer.pre_tokenizer = Whitespace()
            tokenizer.train_from_iterator(corpus, BpeTrainer(vocab_size=hf_size, special_tokens=["[UNK]"]))
            phrase = "the history of the roman empire and unbelievably rare words"
            enc = tokenizer.encode(phrase)
            st.write("Phrase :", phrase)
            st.write("Tokens :", enc.tokens)
            st.write(f"{len(enc.tokens)} tokens pour {len(phrase.split())} mots.")
    with ppl_tab:
        st.subheader("Modèle de langage à bigrammes")
        st.write("Compare les lissages additifs k = 1, 0,1 et 0,01 sur un jeu de test.")
        n_words = st.select_slider("Nombre de mots de text8", [200_000, 500_000, 1_000_000, 2_000_000], value=500_000, key="bigram_n")
        v_size = st.select_slider("Mots fréquents retenus", [2_000, 5_000, 10_000], value=10_000, key="bigram_v")
        if st.button("Calculer les perplexités", key="bigram_go"):
            res, V = calculate_bigram_ppl((w for s in get_text8() for w in s), n_words, v_size)
            st.dataframe([{"k": k, "Perplexité": round(v, 2)} for k, v in res.items()], hide_index=True)
            st.write(f"Vocabulaire effectif V = {V:,}. Perplexité d'un modèle uniforme = V = {V}.")
            st.write(f"Meilleur lissage sur ce test : k = {min(res, key=res.get)}. Plus la perplexité est faible, mieux le modèle prédit les mots du test.")
    with w2v_tab:
        st.subheader("Voisins et analogies Word2Vec")
        n_sent = st.slider("Phrases de text8 à utiliser", 100, 1700, 300, 100, key="w2v_sent")
        epochs = st.slider("Époques Word2Vec", 1, 5, 3, key="w2v_epochs")
        if st.button("Entraîner les 4 variantes", key="w2v_go"):
            models = train_word2vec(n_sent, epochs)
            rows = []
            for name, wv in models.items():
                near = [x for x, _ in wv.most_similar("king", topn=5)]
                analogy = [x for x, _ in wv.most_similar(positive=["king", "woman"], negative=["man"], topn=5)]
                rows.append({"Variante": name, "Voisins de king": ", ".join(near), "Analogie": ", ".join(analogy), "queen dans top 5": "Oui" if "queen" in analogy else "Non"})
            st.dataframe(rows, use_container_width=True, hide_index=True)
            st.markdown("Fenêtres courtes tendent à capturer des contextes locaux; les grandes fenêtres, des associations thématiques. Skip-gram prédit les contextes et peut mieux apprendre les mots rares; CBOW prédit le mot central et est souvent plus rapide. Les sorties réelles dépendent de l'entraînement.")

with tp7:
    st.header("TP 7 — Attention et mini-Transformer")
    att_tab, mini_tab = st.tabs(["Attention & positions", "Mini-GPT caractère"])
    with att_tab:
        st.subheader("Attention depuis zéro — exemples du TD")
        q = k = torch.tensor([[1.,0.],[0.,1.],[1.,1.]])
        v = torch.tensor([[1.,2.],[3.,4.],[5.,6.]])
        causal = st.checkbox("Activer le masque causal", value=True)
        scale = st.checkbox("Diviser les scores par √dₖ", value=True)
        out, weights = attention(q, k, v, causal, scale)
        c1, c2 = st.columns(2)
        with c1:
            st.write("Poids d'attention")
            st.dataframe(weights.numpy().round(4), hide_index=True)
        with c2:
            st.write("Sortie attention × V")
            st.dataframe(out.numpy().round(4), hide_index=True)
        st.markdown("Le masque causal empêche chaque position de regarder les positions futures. Le facteur 1/√dₖ évite des scores trop grands et une distribution softmax trop concentrée.")
        st.subheader("Encodage positionnel sinusoïdal")
        n_pos = st.slider("Nombre de positions", 16, 120, 60)
        pe = sinusoidal_pe(n_pos, 64).numpy()
        fig, ax = plt.subplots(figsize=(9,3)); ax.imshow(pe.T, aspect="auto", cmap="RdBu"); ax.set_xlabel("Position"); ax.set_ylabel("Dimension"); st.pyplot(fig); plt.close(fig)
        st.write("Dimensions basses : variations rapides. Dimensions élevées : variations plus lentes.")
        d_model = st.select_slider("Dimension d du bloc", [64, 128, 256, 512], value=512, key="block_d")
        params_block = 12*d_model*d_model + 13*d_model
        st.metric("Paramètres approximatifs d'un bloc avec biais et normalisations", f"{params_block:,}")
        st.caption("La formule 12d² est l'estimation principale du TD; les biais et normalisations ajoutent des paramètres.")
    with mini_tab:
        st.subheader("Entraîner un petit GPT sur Shakespeare")
        st.write("Entraînement caractère par caractère. Le nombre d'étapes est réduit par défaut pour garder l'expérience utilisable dans l'interface.")
        steps = st.slider("Étapes d'entraînement", 100, 3000, 500, 100, key="char_steps")
        if st.button("Télécharger le corpus et entraîner", key="char_train"):
            text = get_shakespeare()
            chars = sorted(set(text)); stoi = {c:i for i,c in enumerate(chars)}; itos = {i:c for c,i in stoi.items()}
            ids = torch.tensor([stoi[c] for c in text[:300000]], dtype=torch.long)
            split = int(.9*len(ids)); train_data, val_data = ids[:split], ids[split:]
            model = TinyCharGPT(len(chars), block_size=64, d_model=64, heads=4, layers=2)
            opt = torch.optim.AdamW(model.parameters(), lr=1e-3)
            progress = st.progress(0); status = st.empty(); losses=[]; started=time.time()
            model.train()
            for step in range(steps):
                ix = torch.randint(len(train_data)-65, (32,))
                x = torch.stack([train_data[i:i+64] for i in ix]); y=torch.stack([train_data[i+1:i+65] for i in ix])
                logits=model(x); loss=F.cross_entropy(logits.reshape(-1,len(chars)), y.reshape(-1))
                opt.zero_grad(); loss.backward(); opt.step()
                if step % max(1,steps//20)==0 or step==steps-1:
                    with torch.no_grad():
                        jx = torch.randint(len(val_data)-65, (16,))
                        vx = torch.stack([val_data[j:j+64] for j in jx]); vy = torch.stack([val_data[j+1:j+65] for j in jx])
                        vloss = F.cross_entropy(model(vx).reshape(-1,len(chars)), vy.reshape(-1)).item()
                    losses.append((step+1, float(loss.detach()), vloss)); progress.progress((step+1)/steps); status.write(f"Étape {step+1}/{steps} — entraînement {loss.item():.3f} · validation {vloss:.3f}")
            model.eval()
            def generate(seed, length=500, temperature=0.8):
                ids0=torch.tensor([[stoi.get(c,0) for c in seed]], dtype=torch.long)
                for _ in range(length):
                    logits=model(ids0[:,-64:])[:,-1,:]/temperature
                    nxt=torch.multinomial(F.softmax(logits,dim=-1),1)
                    ids0=torch.cat([ids0,nxt],dim=1)
                return "".join(itos[int(i)] for i in ids0[0])
            st.session_state["char_gpt_text"] = generate("ROMEO:", 500)
            st.session_state["char_gpt_loss"] = losses
            st.session_state["char_gpt_params"] = sum(p.numel() for p in model.parameters())
            st.success(f"Entraînement terminé en {time.time()-started:.1f} s.")
        if "char_gpt_text" in st.session_state:
            st.metric("Paramètres du mini-GPT", f"{st.session_state['char_gpt_params']:,}")
            st.text_area("Texte généré", st.session_state["char_gpt_text"], height=220)
            hist=st.session_state["char_gpt_loss"]
            fig, ax=plt.subplots(); ax.plot([x for x,_,_ in hist],[y for _,y,_ in hist],label="entraînement"); ax.plot([x for x,_,_ in hist],[v for _,_,v in hist],label="validation"); ax.set_xlabel("Étape"); ax.set_ylabel("Perte"); ax.legend(); st.pyplot(fig); plt.close(fig)
            st.info("La génération ressemble parfois au format du corpus, mais ce petit modèle ne comprend pas réellement la pièce. Un écart croissant entre les pertes d'entraînement et de validation peut signaler du surapprentissage.")

with tp8:
    st.header("TP 8 — GPT-2, décodage et perplexité")
    st.warning("Le premier chargement télécharge GPT-2 (environ 124 M paramètres). Sur CPU, les générations peuvent prendre du temps.")
    if st.button("Charger GPT-2", key="load_gpt2"):
        tokenizer, model, device = load_gpt2()
        st.session_state["gpt2_ready"] = True
        st.success(f"GPT-2 chargé sur {device} — {sum(p.numel() for p in model.parameters()):,} paramètres; vocabulaire {tokenizer.vocab_size}; contexte {model.config.n_positions} tokens.")
    if st.session_state.get("gpt2_ready"):
        tokenizer, model, device = load_gpt2()
        st.write(f"Appareil : **{device}** · couches : **{model.config.n_layer}** · d_model : **{model.config.n_embd}** · têtes : **{model.config.n_head}**")
        gen_tab, ppl8_tab, icl_tab = st.tabs(["Distribution & génération", "Perplexité", "Zero-shot / few-shot"])
        with gen_tab:
            prompt=st.text_input("Prompt", "The history of artificial intelligence", key="gpt_prompt")
            temp=st.slider("Température", 0.3, 2.0, 1.0, 0.1)
            strategy=st.selectbox("Décodage", ["Glouton", "Faisceau (5)", "Température", "Top-k = 20", "Top-p = 0,9"])
            if st.button("Voir distribution et générer", key="gpt_generate"):
                ids=tokenizer(prompt,return_tensors="pt").input_ids.to(device)
                with torch.no_grad():
                    logits=model(ids).logits[0,-1]
                    probs=F.softmax(logits/temp,dim=-1)
                    top=torch.topk(probs,10)
                st.write("Tokens du prompt :", tokenizer.convert_ids_to_tokens(ids[0]))
                st.dataframe([{"Token": tokenizer.decode([int(i)]), "Probabilité": float(p)} for p,i in zip(top.values,top.indices)], hide_index=True)
                args={"max_new_tokens":80,"pad_token_id":tokenizer.eos_token_id}
                if strategy=="Glouton": args["do_sample"]=False
                elif strategy=="Faisceau (5)": args.update(do_sample=False,num_beams=5,no_repeat_ngram_size=3,early_stopping=True)
                elif strategy=="Température": args.update(do_sample=True,temperature=temp,top_k=0)
                elif strategy=="Top-k = 20": args.update(do_sample=True,top_k=20,temperature=temp)
                else: args.update(do_sample=True,top_p=.9,top_k=0,temperature=temp)
                with torch.no_grad(): out=model.generate(ids,**args)
                st.text_area("Texte généré", tokenizer.decode(out[0],skip_special_tokens=True),height=220)
                st.caption("Température basse rend la distribution plus concentrée; température élevée augmente la diversité mais peut rendre la sortie incohérente. Top-k et top-p limitent les tokens candidats.")
        with ppl8_tab:
            examples={"Phrase naturelle":"The cat sat on the mat and looked out of the window at the birds.","Mots mélangés":"window the at mat birds looked cat the of out on the and sat.","Bruit de lettres":"Xqz plorv knit wub zzad mrrp felt oorg tisk.","Texte répétitif":"the the the the the the the the the the the the"}
            if st.button("Calculer les perplexités", key="gpt_ppl"):
                rows=[]
                for label,text in examples.items():
                    ids=tokenizer(text,return_tensors="pt").input_ids.to(device)
                    with torch.no_grad(): loss=model(ids,labels=ids).loss.item()
                    rows.append({"Texte":label,"Perte (nats/token)":round(loss,3),"Perplexité":round(math.exp(loss),2)})
                st.dataframe(rows,hide_index=True)
                st.write(f"La perplexité d'un modèle uniforme sur {tokenizer.vocab_size:,} tokens vaut {tokenizer.vocab_size:,}. Une perplexité plus faible indique que le modèle juge le texte plus probable.")
        with icl_tab:
            st.markdown("**Zero-shot** : le modèle reçoit la tâche seule. **Few-shot** : le prompt contient des exemples qui montrent le format attendu; les poids ne changent pas.")
            task=st.text_input("Tâche", "Translate English to French")
            source=st.text_input("Texte à traiter", "cheese")
            examples_text=st.text_area("Exemples few-shot (une paire par ligne)", "sea otter => loutre de mer\nplush giraffe => girafe en peluche")
            if st.button("Comparer zero-shot et few-shot", key="gpt_icl"):
                zero=f"{task}: {source} =>"
                few=f"{task}:\n{examples_text}\n{source} =>"
                outputs=[]
                for label,p in [("Zero-shot",zero),("Few-shot",few)]:
                    ids=tokenizer(p,return_tensors="pt").input_ids.to(device)
                    with torch.no_grad(): out=model.generate(ids,max_new_tokens=16,do_sample=False,pad_token_id=tokenizer.eos_token_id)
                    outputs.append({"Mode":label,"Prompt":p,"Continuation":tokenizer.decode(out[0][ids.shape[1]:],skip_special_tokens=True)})
                st.dataframe(outputs,use_container_width=True,hide_index=True)
                st.caption("Les exemples dans le prompt orientent la prédiction en contexte sans mettre à jour les paramètres du modèle.")
    else:
        st.info("Clique sur « Charger GPT-2 » pour afficher les expériences de génération, perplexité et apprentissage en contexte.")

st.divider()
st.caption("Pour un rendu académique, exécute les expériences et ajoute les sorties réellement observées à ton compte rendu.")
