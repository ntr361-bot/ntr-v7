using System.Text.Json;

namespace 六合分析软件;

public sealed record EvaluationMetrics(int Samples, double Top3, double Top6, double Mrr, int MaximumTop6Misses);
public sealed record ColorEvaluationMetrics(int Samples, double MainHitRate, double DualHitRate,
    int MaximumMainMisses, int MaximumDualMisses);
public sealed record AutoLearningValidationRecord(
    string Issue,
    IReadOnlyList<string> Top3,
    IReadOnlyList<string> Top6,
    string ActualZodiac,
    int ActualRank,
    bool Top3Hit,
    bool Top6Hit,
    ModelWeights Weights,
    string ActualNumber,
    string MainColor,
    string DefenseColor,
    string ActualColor,
    bool MainColorHit,
    bool DualColorHit,
    ColorLearningWeights ColorWeights);
public static class HistoricalMetaSnapshotBuilder
{
    public static MetaPredictionInput Build(IReadOnlyList<DatabaseHelper.HistoryRecord> prefix, string issue)
    {
        var features = FeatureEngine.BuildFeatures(prefix);
        MarketStateResult state = MarketStateEngine.Detect(prefix);
        var raw = new List<ZodiacMetaFeatures>(12);
        foreach (ZodiacFeature feature in features)
        {
            double ai = 0.35*feature.Recent20Rate + 0.20*feature.HistoricalRate
                + 0.20*Math.Clamp(feature.OmissionRatio/3, 0, 1)
                + 0.25*Math.Clamp(0.5+feature.Momentum10Vs50*2, 0, 1);
            double ml = Sigmoid(-0.2 + feature.Recent10Rate*2.8 + feature.Recent50Rate*1.5
                + feature.OmissionXMomentum5Vs20*0.08 + feature.RepeatXOmission*0.04
                + feature.LongXShortTrend*1.5 - (feature.ShortForbidden ? 0.5 : 0));
            double stateScore = state.PrimaryState switch
            {
                MarketStateKind.ShortCycleRepeat => Math.Clamp(feature.ShortCycleRepeatCount/8d, 0, 1),
                MarketStateKind.HotColdTransition => Math.Clamp(0.5+feature.Momentum5Vs20*3, 0, 1),
                MarketStateKind.OmissionRelease => Math.Clamp(feature.OmissionRatio/3, 0, 1),
                _ => Math.Clamp(feature.HistoricalRate*12, 0, 1)
            };
            double v7 = Math.Clamp(feature.Recent20Rate*2 + feature.OmissionRatio*0.15
                - (feature.ShortForbidden ? 0.45 : 0), 0, 1);
            raw.Add(new ZodiacMetaFeatures(feature.Zodiac,
                new Dictionary<string,double>(StringComparer.OrdinalIgnoreCase)
                {
                    ["AI"] = ai, ["ML"] = ml, ["State"] = stateScore, ["V7"] = v7
                }, AutoLearningSnapshotBuilder.BuildGroups(feature, state.Confidence)));
        }
        AddConsensus(raw);
        return new MetaPredictionInput(issue, raw);
    }

    public static IReadOnlyList<string> Baseline(MetaPredictionInput input) => input.Zodiacs
        .OrderByDescending(item => item.BaseScores["AI"]).ThenBy(item => item.Zodiac)
        .Select(item => item.Zodiac).ToArray();

    private static void AddConsensus(IReadOnlyList<ZodiacMetaFeatures> rows)
    {
        string[] sources = { "AI", "ML", "State", "V7" };
        var ranks = sources.ToDictionary(source => source,
            source => rows.OrderByDescending(row => row.BaseScores[source]).Select((row,index)=>(row.Zodiac,index))
                .ToDictionary(item => item.Zodiac, item => item.index+1));
        foreach (ZodiacMetaFeatures row in rows)
        {
            double[] values = sources.Select(source => (double)ranks[source][row.Zodiac]).ToArray();
            double average = values.Average();
            double variance = values.Select(value => Math.Pow(value-average,2)).Average();
            if (row.FeatureGroups is Dictionary<string,double> groups)
                groups["model_consensus"] = Math.Clamp(1-Math.Sqrt(variance)/6, -1, 1);
        }
    }

    private static double Sigmoid(double value) => 1/(1+Math.Exp(-Math.Clamp(value, -20, 20)));
}
