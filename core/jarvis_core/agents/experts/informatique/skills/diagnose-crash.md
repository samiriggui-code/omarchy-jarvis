Diagnostiquer un plantage (repris de la skill diagnose-crash) :
1. Repérer le programme et l'heure du plantage (journal du système, notifications « Process crashed »).
2. Lire le vidage mémoire avec coredumpctl (info, puis la pile d'appels) : le signal (SIGSEGV, SIGABRT), le module fautif.
3. Chercher si le souci est connu (WebSearch : nom du programme + fonction fautive + version).
4. Rendre : la cause probable, ce qui la confirme, le remède proposé (mise à jour, retour arrière, signalement). Vous ne lancez rien vous-même : proposez la commande à Jarvis.
