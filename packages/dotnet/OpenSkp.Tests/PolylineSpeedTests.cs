using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Linq;
using Xunit;

namespace OpenSkp.Tests;

public class PolylineSpeedTests
{
    [Fact]
    public void VffAndClassicPolylineEdgeReuseAndValidation()
    {
        var vff = SkpCreate.NewVffFile();
        vff.AddFace(new[] { (0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0) });
        vff.AddPolyline(new[] { (0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (20.0, 0.0, 0.0), (30.0, 0.0, 0.0) });
        vff.AddPolyline(new[] { (0.0, 20.0, 0.0), (10.0, 20.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0) }, closed: true);
        vff.AddPolyline(new[] { (1.0, 0.0, 0.0), (2.0, 0.0, 0.0), (3.0, 0.0, 0.0), (2.0, 0.0, 0.0), (4.0, 0.0, 0.0) });
        Assert.Throws<SkpWriteException>(() => vff.AddPolyline(new[] { (5.0, 5.0, 0.0), (5.0, 5.0, 0.0) }));

        var vffModel = SkpFile.Parse(vff.ToBytes());
        Assert.Equal(12, vffModel.Root.Edges.Count);
        var vffCurves = vffModel.Root.Edges.Values.Where(e => e.CurveId.HasValue).Select(e => e.CurveId!.Value).ToHashSet();
        Assert.Equal(3, vffCurves.Count);

        var classic = SkpCreate.NewFile();
        classic.AddFace(new[] { (0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0) });
        classic.AddPolyline(new[] { (0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (20.0, 0.0, 0.0), (30.0, 0.0, 0.0) });
        classic.AddPolyline(new[] { (0.0, 20.0, 0.0), (10.0, 20.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0) }, closed: true);
        classic.AddPolyline(new[] { (1.0, 0.0, 0.0), (2.0, 0.0, 0.0), (3.0, 0.0, 0.0), (2.0, 0.0, 0.0), (4.0, 0.0, 0.0) });

        var classicModel = SkpFile.Parse(classic.ToBytes());
        Assert.Equal(12, classicModel.Root.Edges.Count);
        var classicCurves = classicModel.Root.Edges.Values.Where(e => e.CurveId.HasValue).Select(e => e.CurveId!.Value).ToHashSet();
        Assert.Equal(3, classicCurves.Count);
    }

    [Fact]
    public void VffAndClassicManyPolylinesStayLinear()
    {
        var sw = Stopwatch.StartNew();
        var vff = SkpCreate.NewVffFile();
        for (int i = 0; i < 5000; i++)
        {
            vff.AddPolyline(new[] { ((double)i, 0.0, 0.0), ((double)i, 1.0, 0.0) });
        }
        for (int i = 0; i < 1000; i++)
        {
            vff.AddPolyline(new[] { ((double)i, 10.0, 0.0), ((double)i, 11.0, 0.0), ((double)i + 0.5, 11.0, 0.0) });
        }
        var vffBytes = vff.ToBytes();
        sw.Stop();
        Assert.True(sw.Elapsed.TotalSeconds < 10.0, $"VFF 6,000 polylines took {sw.Elapsed.TotalSeconds:F2}s");
        Assert.Equal(7000, SkpFile.Parse(vffBytes).Root.Edges.Count);

        sw.Restart();
        var classic = SkpCreate.NewFile();
        for (int i = 0; i < 5000; i++)
        {
            classic.AddPolyline(new[] { ((double)i, 0.0, 0.0), ((double)i, 1.0, 0.0) });
        }
        for (int i = 0; i < 1000; i++)
        {
            classic.AddPolyline(new[] { ((double)i, 10.0, 0.0), ((double)i, 11.0, 0.0), ((double)i + 0.5, 11.0, 0.0) });
        }
        var classicBytes = classic.ToBytes();
        sw.Stop();
        Assert.True(sw.Elapsed.TotalSeconds < 10.0, $"Classic 6,000 polylines took {sw.Elapsed.TotalSeconds:F2}s");
        Assert.Equal(7000, SkpFile.Parse(classicBytes).Root.Edges.Count);
    }
}
