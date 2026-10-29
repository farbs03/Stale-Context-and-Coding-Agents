# Candidate eba35f0b54ef (IDENT: `brentRoot`)

- **Sample position:** 38 (PILOT)
- **Repo:** [renggli/dart-data](https://github.com/renggli/dart-data), file `AGENTS.md`
- **Context file at version (permalink):** https://github.com/renggli/dart-data/blob/1f91fcbfdaa36d16316f4a47df3050bcacca090a/AGENTS.md#L12
- **Version written:** 2026-10-11, commit [1f91fcbfda](https://github.com/renggli/dart-data/commit/1f91fcbfdaa36d16316f4a47df3050bcacca090a)
- **Version live until:** commit [a963052cc6](https://github.com/renggli/dart-data/commit/a963052cc6a78e80d3e40ef2d24b16c1c3d1346e)

## Stale line (±3 lines)

````text
      9 | 
     10 | ## API Design Principles & Architectural Goals
     11 | 
>>   12 | - **Solution-Oriented Naming**: Public APIs must be named after the mathematical problems or solutions they provide (e.g., `solve`, `integrate`, `derivative`, `gradient`, `hessian`, `jacobian`, `minimize`, `solveOde`, `curveFit`), not internal algorithm or author names (e.g., avoid top-level `brentRoot`, `gaussKronrod`, `rk4`, `levenbergMarquardt`, `nelderMead`). Algorithm techniques should be selected via typed enums (`RootMethod`, `IntegrationMethod`, `OptimizationMethod`, `OdeMethod`) with robust defaults.
     13 | - **Symmetry & Decoupling Between Numeric and Symbolic**: Maintain clean, parallel APIs and terminology across `package:data/numeric.dart` and `package:data/symbolic.dart`. The `numeric` subsystem is a foundational mathematical layer that must have zero knowledge of or dependencies on `symbolic` (no circular imports; strictly typed function closures like `double Function(double)`, eliminating runtime `dynamic` dispatch). The `symbolic` subsystem bridges into `numeric` via high-speed compiled evaluation closures (`expr.toFunction1D()`, `expr.toVectorFunction()`).
     14 | - **Mathematical Completeness & Ergonomics**: Preserve analytical and numerical capabilities: infinite/semi-infinite integration domains via coordinate substitution ($[-\infty, \infty]$, $[a, \infty)$, $(-\infty, b]$), singular pole partitioning, convergence error/warning contracts, high-order differentiation stencils (orders 1–6, up to 8 points), high-level parametric curve fitting with confidence metrics, coordinate sampling grids (`linearSpaced`, `logarithmicSpaced`, `geometricSpaced`), natural 2D matrix indexing (`matrix[r][c]`), general least-squares matrix solves (`Matrix.solve` for rectangular and matrix RHS), and memory-efficient sparse polynomials.
     15 | 
````

## Cause commit

[662f4f4891](https://github.com/renggli/dart-data/commit/662f4f48919d64397ce731550189383f86b8910d) (2026-10-11): Unify algorithm-centric functions into canonical solution-oriented APIs


````diff
--- a/example/numeric_demo.dart
+++ b/example/numeric_demo.dart
-  final brentR = brentRoot((double x) => math.cos(x) - x, 0.0, 1.0);
--- a/lib/data.dart
+++ b/lib/data.dart
-///   ([brentRoot], [newtonRaphson]), numerical integration ([adaptiveSimpson], [gaussKronrod]), ODE solvers ([rk4]),
--- a/lib/numeric.dart
+++ b/lib/numeric.dart
-/// - **Root Finding**: [brentRoot] (Brent-Dekker method with guaranteed convergence),
-///   final root = brentRoot((double x) => cos(x) - x, 0.0, 1.0);
--- a/lib/src/numeric/root_finding.dart
+++ b/lib/src/numeric/root_finding.dart
-/// final root = brentRoot((x) => x * x - 4.0, 0.0, 5.0); // 2.0
-double brentRoot(
--- a/test/doc_examples_test.dart
+++ b/test/doc_examples_test.dart
-      final rootBrent = brentRoot((double x) => x * x - 4.0, 0.0, 5.0);
-      final root = brentRoot((double x) => math.cos(x) - x, 0.0, 1.0);
--- a/test/numeric/root_finding_test.dart
+++ b/test/numeric/root_finding_test.dart
-      final root = brentRoot(function, 0.0, 1.0);
-      final root = brentRoot(expr, 1.0, 3.0, variable: 'x');
-      check(brentRoot((double x) => double.nan, 0.0, 1.0)).isNaN();
-      check(brentRoot(fn, 0.0, 5.0)).isCloseTo(3.0, 1e-9);
-      check(() => brentRoot(function, 1.0, 2.0)).throws<ArgumentError>();
-      check(() => brentRoot('not-a-func', 0.0, 1.0)).throws<ArgumentError>();
````

## Fix

[98ef25a88e](https://github.com/renggli/dart-data/commit/98ef25a88e689a7fbf710eb7fee46f0948e38a76) (2026-10-21, line_changed): Update documentation, examples, development charter, and changelog

- Stale duration: 10.48 days
- Correction-message flag (heuristic): True

## Resolution evidence (heuristic detector)

- **At version commit (S):** 'brentRoot' occurs in non-doc files (e.g. example/numeric_demo.dart, lib/data.dart, lib/numeric.dart)
- **At end of live window (E):** 'brentRoot' not found in non-doc files
