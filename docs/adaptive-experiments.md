# Adaptive experiments

`motionproof/adaptive/sampler.py`. Active-learning reliability (AK-MCS, Echard et al. 2011).

1. Space-filling initial design of true simulations.
2. Limit state `g` = minimum normalised constraint margin (assembly violations count as
   failures); `g < 0` fails.
3. A Gaussian process (squared-exponential kernel; length scale, nugget and process variance by
   marginal likelihood) is fitted to the inputs most associated with `g` in the initial design
   (default up to 8); the others still vary and enter the nugget.
4. Over a population drawn from the real input distributions, the next true simulation is the
   point whose predicted sign is least certain (`U = |mean| / std` smallest).
5. Stop on budget, wall clock, cancellation, all points classified (`U >= 2`) or a stable
   estimate. Convergence stops require at least 10 adaptive simulations and a leave-one-out
   Q2 >= 0.5; a surrogate that does not predict the response cannot declare convergence.

Reported separately: true simulations and simulated failures (observations), and the surrogate's
predicted failure fraction (a prediction). The fraction is the mean probability of failure over
the population, `Phi(-mean / spread)`, where the spread includes the nugget: what the inputs left
out of the surrogate do. Counting the points whose predicted mean fails would be right only for a
surrogate that explains everything. With 20 inputs that all matter and 8 in the surrogate
(`P(fail) = 6.7 %` exactly, 90 simulations, 8 seeds) the count gives 0.2 %, the reported fraction
5.7 % (rms error 1.6 points).

Measured (benchmark K, 10 seeds): for `P(fail) = 1.35e-3` the adaptive run stopped after 22
true evaluations on average (budget 60) with a median relative error of 0.14; random sampling
with the same number of evaluations saw no failure, so its estimate was 0 (relative error 1.0). On the
reference reversal experiment (28 inputs, response dominated by payload through gear-flank
switching) the surrogate never became predictive (Q2 about 0.2) and the run says so; adaptive
sampling gives no benefit there. With the payload held constant (27 inputs, lost motion of at
most 6.0 mrad, 120 simulations) Q2 reaches 0.49, the fraction is 8.9 %, and 1,200 random
assemblies give 22.2 %: below Q2 = 0.5 the fraction must not be used, and the run and the screen
say that too.
