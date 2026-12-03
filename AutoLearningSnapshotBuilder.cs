using System.Text.Json;

namespace 六合分析软件;

public sealed record AutoLearningSnapshot(
    MetaPredictionInput Input,
    IReadOnlyList<string> BaselineRanking,
    MetaPredictionResult Result,
    ModelWeights Weights,
    IReadOnlyDictionary<string, double>? MetaCoefficients = null)
{
    public string FinalRankingJson => JsonSerializer.Serialize(Result.Ranking.Select(item => item.Zodiac));
    public string BaseModelScoresJson => JsonSerializer.Serialize(Input.Zodiacs.ToDictionary(item => item.Zodiac, item => item.BaseScores));
    public string FeatureSnapshotJson => JsonSerializer.Serialize(Input);
    public string WeightSnapshotJson => JsonSerializer.Serialize(Weights);
}

public static class AutoLearningSnapshotBuilder
{
    public static Dictionary<string, double> BuildGroups(ZodiacFeature feature, double stateConfidence)
    {
        return new Dictionary<string, double>(StringComparer.OrdinalIgnoreCase)
        {
            ["frequency"] = Clip(feature.Recent20Rate*6 - 0.5),
            ["omission"] = Clip((feature.OmissionRatio-1)/2),
            ["cycle"] = Clip(feature.LongXShortTrend*4),
            ["momentum"] = Clip((feature.Momentum5Vs20+feature.Momentum10Vs50)*4),
            ["repeat"] = Clip(feature.RepeatFrequencyTrend/3),
            ["trend"] = Clip(feature.Momentum20Vs100*5),
            ["market_state"] = Clip((stateConfidence-0.25)*1.5),
            ["model_consensus"] = 0
        };
    }

    private static void AddConsensus(IReadOnlyList<ZodiacMetaFeatures> rows)
    {
        string[] sources = { "AI", "ML", "State", "V7" };
        var ranks = sources.ToDictionary(source => source,
            source => rows.OrderByDescending(row => row.BaseScores[source]).Select((row,index) => (row.Zodiac,index))
                .ToDictionary(item => item.Zodiac, item => item.index+1));
        foreach (ZodiacMetaFeatures row in rows)
        {
            double[] values = sources.Select(source => (double)ranks[source][row.Zodiac]).ToArray();
            double variance = values.Select(value => Math.Pow(value-values.Average(),2)).Average();
            if (row.FeatureGroups is Dictionary<string,double> writable)
                writable["model_consensus"] = Clip(1-Math.Sqrt(variance)/6);
        }
    }

    private static double Scale(double value, double min, double max) =>
        max <= min ? 0.5 : Math.Clamp((value-min)/(max-min), 0, 1);
    private static double Clip(double value) => Math.Clamp(double.IsFinite(value) ? value : 0, -1, 1);
}
