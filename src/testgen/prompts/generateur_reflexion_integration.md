Tu écris des tests d'intégration pytest pour le service web construit par `$entry_point()` (module `solution`). Les tests ont été exécutés : voici le retour de l'exécution. Le service est CORRECT : si un test échoue, c'est le test qui se trompe.

## Spécification de l'API
$spec

## Code du service (module `solution`, numéros de ligne à gauche)
```
$source_numerote
```

## Tests déjà validés (ne pas les réécrire)
$tests_valides

## Tests qui échouent sur le service correct
$tests_en_echec

## Couverture des tests validés
$couverture

## Ce qu'on attend
- Pour chaque test en échec : relis la spécification. Si l'oracle était faux, renvoie le test CORRIGÉ (même nom). Si le comportement n'est pas garanti par la spécification, abandonne-le.
- Ajoute des tests NOUVEAUX pour exécuter les lignes et branches manquantes, et pour les cas limites non encore testés.
- Entre 1 et $max_tests tests au total, sans répéter un test déjà validé.
