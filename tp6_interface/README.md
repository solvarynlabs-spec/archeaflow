# Projet Streamlit — TP 6, TP 7 et TP 8

Interface pédagogique en français pour les trois travaux pratiques d'IA générative.

## Lancer l'application

```bash
pip install -r requirements.txt
streamlit run app.py
```

Les expériences qui utilisent text8, Shakespeare ou GPT-2 téléchargent les ressources à la demande. Une connexion Internet est requise pour leur premier lancement. GPT-2 est volumineux; son chargement peut prendre du temps, surtout sur CPU.

## Contenu

- **TP 6** : fusions BPE, entraînement d'un tokeniseur Hugging Face, perplexité d'un modèle à bigrammes et comparaison de variantes Word2Vec.
- **TP 7** : attention avec et sans masque causal, visualisation de l'encodage positionnel, entraînement d'un petit modèle caractère par caractère et génération.
- **TP 8** : distribution du prochain token avec GPT-2, stratégies de décodage, perplexité et comparaison zero-shot/few-shot.

Les valeurs et sorties textuelles sont calculées par l'application lors de l'exécution. Elles peuvent varier selon les versions des bibliothèques, le matériel et les paramètres choisis.
