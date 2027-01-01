using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.Json.Serialization;

namespace 六合分析软件;

public sealed record DailyAiPrediction(
    [property: JsonPropertyName("analysis_periods")] int AnalysisPeriods,
    [property: JsonPropertyName("top3")] IReadOnlyList<string> Top3,
    [property: JsonPropertyName("top6")] IReadOnlyList<string> Top6,
    [property: JsonPropertyName("numbers")] IReadOnlyList<int> Numbers,
    [property: JsonPropertyName("confidence")] string Confidence,
    [property: JsonPropertyName("best_model")] string BestModel,
    [property: JsonPropertyName("ranking")] IReadOnlyList<CloudZodiacSnapshot> Ranking,
    [property: JsonPropertyName("factor_scores")] IReadOnlyDictionary<string, CloudFactorSnapshot> FactorScores,
    [property: JsonPropertyName("final_ranking_json")] string FinalRankingJson,
    [property: JsonPropertyName("base_model_scores_json")] string BaseModelScoresJson,
    [property: JsonPropertyName("feature_snapshot_json")] string FeatureSnapshotJson,
    [property: JsonPropertyName("weight_snapshot_json")] string WeightSnapshotJson);

public static class DailyPredictionAutomation
{
    private static readonly JsonSerializerOptions JsonOptions = new() { WriteIndented = true };

    public static string Generate(long targetIssue, string outputDirectory, bool force = false, bool dryRun = false)
    {
        string outputFile = Path.Combine(outputDirectory, $"{targetIssue}.json");
        if (File.Exists(outputFile) && !force)
        {
            Console.WriteLine($"[INFO] 第{targetIssue}期全部预测记录已存在，已跳过");
            return outputFile;
        }
        if (dryRun)
        {
            Console.WriteLine($"[SUCCESS] 第{targetIssue}期全功能预测检查通过（dry-run）");
            return outputFile;
        }

        Console.WriteLine($"[INFO] 开始生成第{targetIssue}期全部预测结果");
        string issue = targetIssue.ToString();
        var result = AIEngine.GenerateForAutomation(AISettings.AllHistoryModeValue, issue);
        if (result.Top3.Count != 3 || result.Top6.Count != 6)
            throw new InvalidDataException("全历史模型预测结果不完整");
        AIEngine.SavePredictionHistory(result);
        var history = DatabaseHelper.GetLatestHistory(int.MaxValue);
        V7PredictionHistoryService.SaveAll(issue, history);
        var score = PredictionScoreService.Predict(Math.Max(1, history.Count), checked((int)(targetIssue / 1000)));
        if (score.Predictions.Count < 6)
            throw new InvalidDataException("综合评分结果不完整");

        var document = new
        {
            issue = targetIssue,
            generated_at = DateTimeOffset.Now.ToString("O"),
            status = "success",
            model_version = AIEngine.Version,
            source_issue = long.Parse(DatabaseHelper.GetLatestPeriod()),
            ai_zodiac = new Dictionary<string, DailyAiPrediction>
            {
                [ExperimentModels.AllHistory] = CreateCompletePrediction(result)
            },
            comprehensive_score = score.Predictions.Take(6).Select(item => new
            {
                zodiac = item.Zodiac, numbers = item.Number, total_score = item.TotalScore,
                confidence = item.Confidence, reason = item.Reason
            }).ToArray(),
            validation = new { passed = true, warnings = Array.Empty<string>() },
            verification = new
            {
                status = "pending",
                actual_number = (string?)null,
                actual_zodiac = (string?)null,
                message = "等待开奖"
            }
        };

        AtomicWrite(outputFile, document);
        UpdateLatest(outputDirectory, targetIssue, document.generated_at);
        UpdateManifest(outputDirectory);
        Console.WriteLine($"[SUCCESS] 第{targetIssue}期全部预测结果已保存");
        return outputFile;
    }

    // The cloud archive is a transport of the exact local prediction snapshot, never a web-only summary.
    private static DailyAiPrediction CreateCompletePrediction(AIEngine.PredictResult result)
    {
        var ordered=result.AllScores.OrderByDescending(x=>x.TotalScore).ThenBy(x=>x.Zodiac,StringComparer.Ordinal).ToArray();
        var ranking=ordered.Select((x,i)=>new CloudZodiacSnapshot{Zodiac=x.Zodiac,Rank=i+1,TotalScore=x.TotalScore}).ToArray();
        var factors=ordered.ToDictionary(x=>x.Zodiac,x=>new CloudFactorSnapshot{Frequency=x.FrequencyScore,Trend=x.RecentTrendScore,
            Omission=x.OmissionScore,HotCold=x.HotColdScore,Period=x.PeriodPatternScore,Consecutive=x.ConsecutiveScore,EightZodiac=x.EightZodiacScore});
        return new(result.AnalysisPeriods,result.Top3.ToArray(),result.Top6.ToArray(),result.RecommendedNumbers.ToArray(),result.Confidence,result.BestModel,
            ranking,factors,JsonSerializer.Serialize(ranking.Select(x=>x.Zodiac)),JsonSerializer.Serialize(ordered.ToDictionary(x=>x.Zodiac,x=>x.TotalScore)),
            JsonSerializer.Serialize(ordered),JsonSerializer.Serialize(new{result.AnalysisPeriods,Model="V65RuleScoringEngine"}));
    }
    public static IReadOnlyList<long> GenerateMissing(string predictionDirectory, string outputDirectory,
        long? requestedIssue = null, long? startIssue = null, bool force = false, bool dryRun = false,
        bool preserveFrozen = false, bool settleExisting = true)
    {
        if (preserveFrozen && force) throw new InvalidOperationException("Frozen production predictions cannot be forced");
        DatabaseHelper.InitializeDatabase();
        long[] draws = DatabaseHelper.GetLatestHistory(int.MaxValue)
            .Select(record => long.Parse(record.Period)).OrderBy(issue => issue).ToArray();
        if (draws.Length == 0) throw new InvalidDataException("历史数据为空");

        long nextIssue = IssueNumber.Next(draws[^1]);
        long firstPublished = startIssue ??
            EnumerateIssues(predictionDirectory).DefaultIfEmpty(nextIssue).Min();
        long[] targets = requestedIssue.HasValue
            ? new[] { requestedIssue.Value }
            : draws.Where(issue => issue >= firstPublished).Append(nextIssue).Distinct().ToArray();
        targets = targets.Where(issue => force ||
            !File.Exists(Path.Combine(outputDirectory, $"{issue}.json")) ||
            !File.Exists(Path.Combine(predictionDirectory, $"{issue}.json"))).OrderBy(issue => issue).ToArray();

        foreach (long target in targets)
        {
            long prior = draws.LastOrDefault(issue => issue < target);
            if (prior == 0) throw new InvalidDataException($"第{target}期没有可用的前置开奖数据");
            Console.WriteLine($"[INFO] 补齐第{target}期，数据截止第{prior}期");
            using (DatabaseHelper.UseHistoryThroughIssue(prior))
            {
                PredictionAutomation.Run(new PredictionRunOptions
                {
                    Issue = target, Force = force, DryRun = dryRun, OutputDirectory = predictionDirectory
                });
                Generate(target, outputDirectory, force, dryRun);
            }
        }
        if (targets.Length == 0) Console.WriteLine("[SUCCESS] 所有预测功能的每期记录已齐全");
        if (!dryRun)
        {
            if (settleExisting)
            {
                int verified = VerifyPublishedPredictions(outputDirectory);
                Console.WriteLine($"[INFO] 已写入{verified}期预测命中结果");
            }
            UpdateManifest(outputDirectory);
        }
        return targets;
    }

    public static int VerifyPublishedPredictions(string directory, IReadOnlySet<long>? eligibleIssues = null)
    {
        var draws = DatabaseHelper.GetLatestHistory(int.MaxValue)
            .Where(record => long.TryParse(record.Period, out _))
            .ToDictionary(record => long.Parse(record.Period));
        int updated = 0;

        foreach (long issue in EnumerateIssues(directory).OrderBy(value => value))
        {
            if (eligibleIssues is not null && !eligibleIssues.Contains(issue)) continue;
            if (!draws.TryGetValue(issue, out DatabaseHelper.HistoryRecord? draw)) continue;
            string path = Path.Combine(directory, $"{issue}.json");
            JsonObject root = JsonNode.Parse(File.ReadAllText(path))?.AsObject()
                ?? throw new InvalidDataException($"第{issue}期预测文件无法解析");
            JsonObject? existing = root["verification"] as JsonObject;
            if (existing?["status"]?.GetValue<string>() == "verified" &&
                (existing["actual_number"]?.GetValue<string>() != draw.SpecialNumber ||
                 existing["actual_zodiac"]?.GetValue<string>() != draw.SpecialZodiac))
                throw new InvalidDataException($"Frozen settlement conflicts with original draw: {issue}");
            if (existing?["status"]?.GetValue<string>() == "verified" &&
                existing["actual_number"]?.GetValue<string>() == draw.SpecialNumber &&
                existing["actual_zodiac"]?.GetValue<string>() == draw.SpecialZodiac)
                continue;

            var aiResults = new JsonObject();
            if (root["ai_zodiac"] is JsonObject ai)
            {
                foreach ((string period, JsonNode? value) in ai)
                {
                    if (period is not ("v65_all" or "v65-all" or "all" or "0") || value is not JsonObject item) continue;
                    bool top3Hit = ContainsZodiac(item["top3"], draw.SpecialZodiac);
                    bool top6Hit = ContainsZodiac(item["top6"], draw.SpecialZodiac);
                    item["actual_zodiac"] = draw.SpecialZodiac;
                    item["top3_hit"] = top3Hit;
                    item["top6_hit"] = top6Hit;
                    aiResults[period] = new JsonObject
                    {
                        ["top3_hit"] = top3Hit,
                        ["top6_hit"] = top6Hit,
                        ["top3_result"] = top3Hit ? "命中" : "未命中",
                        ["top6_result"] = top6Hit ? "命中" : "未命中"
                    };
                }
            }

            MarkRanking(root["comprehensive_score"], draw.SpecialZodiac);
            root["verification"] = new JsonObject
            {
                ["status"] = "verified",
                ["verified_at"] = DateTimeOffset.Now.ToString("O"),
                ["actual_number"] = draw.SpecialNumber,
                ["actual_zodiac"] = draw.SpecialZodiac,
                ["ai_zodiac"] = aiResults,
                ["message"] = "已按真实开奖结果验算"
            };
            AtomicWrite(path, root);
            updated++;
        }

        return updated;
    }

    private static bool ContainsZodiac(JsonNode? node, string actual) =>
        node is JsonArray array && array.Any(item => item?.GetValue<string>() == actual);

    private static void MarkRanking(JsonNode? node, string actual)
    {
        if (node is not JsonArray array) return;
        foreach (JsonNode? value in array)
        {
            if (value is not JsonObject item) continue;
            bool hit = item["zodiac"]?.GetValue<string>() == actual;
            item["hit"] = hit;
            item["result"] = hit ? "命中" : "未命中";
        }
    }

    public static string UpdateManifest(string directory)
    {
        long[] issues = EnumerateIssues(directory).Distinct().OrderBy(issue => issue).ToArray();
        if (issues.Length == 0) throw new InvalidDataException("没有可写入清单的预测记录");
        string updatedAt = DateTimeOffset.Now.ToString("O");
        string path = Path.Combine(directory, "manifest.json");
        AtomicWrite(path, new
        {
            status = "success",
            updated_at = updatedAt,
            latest_issue = issues[^1],
            records = issues.Select(issue => $"{issue}.json").ToArray()
        });

        JsonElement[] predictions = issues.Select(issue =>
        {
            using JsonDocument document = JsonDocument.Parse(
                File.ReadAllBytes(Path.Combine(directory, $"{issue}.json")));
            return document.RootElement.Clone();
        }).ToArray();
        AtomicWrite(Path.Combine(directory, "history.json"), new
        {
            status = "success",
            updated_at = updatedAt,
            latest_issue = issues[^1],
            predictions
        });
        return path;
    }

    private static IEnumerable<long> EnumerateIssues(string directory) => Directory.Exists(directory)
        ? Directory.EnumerateFiles(directory, "*.json").Select(Path.GetFileNameWithoutExtension)
            .Select(name => long.TryParse(name, out long issue) ? issue : 0).Where(issue => issue > 0)
        : Array.Empty<long>();

    private static void UpdateLatest(string directory, long issue, string generatedAt)
    {
        string path = Path.Combine(directory, "latest.json");
        if (File.Exists(path))
        {
            using JsonDocument existing = JsonDocument.Parse(File.ReadAllBytes(path));
            if (existing.RootElement.GetProperty("latest_issue").GetInt64() > issue) return;
        }
        AtomicWrite(path, new { latest_issue = issue, prediction_file = $"{issue}.json", updated_at = generatedAt, status = "success" });
    }

    private static void AtomicWrite<T>(string path, T value)
    {
        string json = JsonSerializer.Serialize(value, JsonOptions);
        // Forecast files keep their existing freeze guard. Only mutable aggregate
        // envelopes may ignore their publication timestamp.
        if ((Path.GetFileName(path) is "manifest.json" or "history.json") &&
            StableSnapshotFile.HasSameContent(path, json, "updated_at")) return;
        Directory.CreateDirectory(Path.GetDirectoryName(Path.GetFullPath(path))!);
        string temporary = path + $".{Guid.NewGuid():N}.tmp";
        try
        {
            File.WriteAllText(temporary, json);
            using JsonDocument parsed = JsonDocument.Parse(File.ReadAllBytes(temporary));
            if (parsed.RootElement.GetProperty("status").GetString() != "success")
                throw new InvalidDataException("预测记录校验失败");
            File.Move(temporary, path, true);
        }
        finally { if (File.Exists(temporary)) File.Delete(temporary); }
    }
}
