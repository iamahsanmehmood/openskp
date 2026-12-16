using System;
using System.Collections.Generic;
using System.Linq;
using OpenSkp;
using Xunit;

namespace OpenSkp.Tests
{
    public class CreateScenesTests
    {
        private static readonly (double X, double Y, double Z)[] Square =
        {
            (0.0, 0.0, 0.0),
            (100.0, 0.0, 0.0),
            (100.0, 100.0, 0.0),
            (0.0, 100.0, 0.0),
        };

        private static (SkpBuilder Builder, int Roof, int Plan) TwoLayerModel()
        {
            var b = SkpCreate.NewFile();
            int wood = b.AddMaterial("Wood", (200, 160, 120));
            int roof = b.AddLayer("Roof");
            int plan = b.AddLayer("Plan", hidden: true);
            using (var g = b.AddGroup("Roof", layer: roof))
            {
                g.AddFace(Square, material: wood);
            }
            using (var g = b.AddGroup("Plan", layer: plan))
            {
                g.AddFace(Square.Select(p => (p.X + 300.0, p.Y, p.Z)).ToArray(), material: wood);
            }
            return (b, roof, plan);
        }

        [Fact]
        public void AddSceneRoundTripsCamerasHiddenLayersAndSelection()
        {
            var (b, roof, plan) = TwoLayerModel();
            b.AddScene("Roof", (-200.0, -400.0, 150.0), (50.0, 50.0, 0.0), hiddenLayers: new[] { plan });
            b.AddScene(
                "Plan",
                (350.0, 50.0, 1000.0),
                (350.0, 50.0, 0.0),
                perspective: false,
                orthoHeight: 150.0,
                hiddenLayers: new[] { roof, plan, roof });
            b.AddScene("Both", (0.0, -500.0, 300.0), (150.0, 50.0, 0.0), up: (0.0, 0.0, 1.0), fov: 50.0);

            var model = SkpFile.Parse(b.ToBytes());
            Assert.Equal(new[] { "Roof", "Plan", "Both" }, model.Pages.Select(p => p.Name).ToArray());
            Assert.Equal(new[] { true, false, false }, model.Pages.Select(p => p.Selected).ToArray());

            var roofScene = model.Pages[0];
            Assert.Equal((-200.0, -400.0, 150.0), roofScene.Eye);
            Assert.Equal((50.0, 50.0, 0.0), roofScene.Target);
            Assert.False(roofScene.Parallel);
            Assert.Equal(35.0, roofScene.Fov, 9);
            Assert.Equal(new[] { "Plan" }, roofScene.HiddenLayers);
            Assert.True(roofScene.Up.HasValue);
            var up = roofScene.Up!.Value;
            double dot = 250.0 * up.Item1 + 450.0 * up.Item2 - 150.0 * up.Item3;
            Assert.True(Math.Abs(dot) < 1e-9);
            Assert.True(up.Item3 > 0.0);

            var planScene = model.Pages[1];
            Assert.True(planScene.Parallel);
            Assert.Equal(150.0, planScene.OrthoHeight, 9);
            Assert.Equal((0.0, 1.0, 0.0), planScene.Up);
            Assert.Equal(new[] { "Roof", "Plan" }, planScene.HiddenLayers);

            var bothScene = model.Pages[2];
            Assert.False(bothScene.Parallel);
            Assert.Equal(50.0, bothScene.Fov, 9);
            Assert.Equal((0.0, 0.0, 1.0), bothScene.Up);
            Assert.Empty(bothScene.HiddenLayers);
        }

        [Fact]
        public void AddSceneHandlesSlotsPastShortRefRange()
        {
            var (b, roof, plan) = TwoLayerModel();
            for (int k = 0; k < 2400; k++)
            {
                double ox = 150.0 * (k % 60);
                double oy = 150.0 * (k / 60);
                b.AddFace(Square.Select(p => (p.X + ox, p.Y + oy, p.Z - 50.0)).ToArray());
            }
            b.AddScene("A", (-200.0, -400.0, 150.0), (50.0, 50.0, 0.0), hiddenLayers: new[] { plan });
            b.AddScene("B", (0.0, -500.0, 300.0), (150.0, 50.0, 0.0), hiddenLayers: new[] { roof });

            var model = SkpFile.Parse(b.ToBytes());
            Assert.Equal(2, model.Pages.Count);
            Assert.Equal("A", model.Pages[0].Name);
            Assert.Equal(new[] { "Plan" }, model.Pages[0].HiddenLayers);
            Assert.Equal("B", model.Pages[1].Name);
            Assert.Equal(new[] { "Roof" }, model.Pages[1].HiddenLayers);
        }

        [Fact]
        public void AddSceneCarriesDocumentOptionsStyleItems()
        {
            byte[] Build(Dictionary<int, double> items)
            {
                var b = SkpCreate.NewFile();
                b.AddFace(Square);
                b.SetDocumentOptions(new DocumentOptions { StyleItems = items });
                b.AddScene("One", (0.0, -50.0, 20.0), (5.0, 5.0, 0.0));
                return b.ToBytes();
            }

            var plain = Build(new Dictionary<int, double>());
            var changed = Build(new Dictionary<int, double> { [1006] = 0.0, [1007] = 5.0 });
            Assert.NotEqual(plain, changed);
            var model = SkpFile.Parse(changed);
            Assert.Single(model.Pages);
            Assert.Equal("One", model.Pages[0].Name);
        }

        [Fact]
        public void AddSceneRejectsBadInputs()
        {
            var (b, _, _) = TwoLayerModel();
            var mBuilder = SkpCreate.NewFile();
            int red = mBuilder.AddMaterial("Red", (255, 0, 0));
            mBuilder.AddFace(Square);

            Assert.Throws<SkpWriteException>(() => b.AddScene("", (0, -100, 50), (0, 0, 0)));
            Assert.Throws<SkpWriteException>(() => b.AddScene(new string('x', 255), (0, -100, 50), (0, 0, 0)));
            Assert.Throws<SkpWriteException>(() => b.AddScene(string.Concat(Enumerable.Repeat("\U0001F3E0", 128)), (0, -100, 50), (0, 0, 0)));
            Assert.Throws<SkpWriteException>(() => b.AddScene("\ud800", (0, -100, 50), (0, 0, 0)));
            Assert.Throws<SkpWriteException>(() => b.AddScene("S", (1, 2, 3), (1, 2, 3)));
            Assert.Throws<SkpWriteException>(() => b.AddScene("S", (1, 2, 3), (1, 2, 3), up: (0, 0, 1)));
            Assert.Throws<SkpWriteException>(() => b.AddScene("S", (double.NaN, 0, 0), (0, 0, 0)));
            Assert.Throws<SkpWriteException>(() => b.AddScene("S", (0, -100, 50), (0, 0, 0), up: (0, 0, 0)));
            Assert.Throws<SkpWriteException>(() => b.AddScene("S", (0, -100, 50), (0, 0, 0), up: (0, 100, -50)));
            Assert.Throws<SkpWriteException>(() => b.AddScene("S", (0, -100, 50), (0, 0, 0), fov: 0.0));
            Assert.Throws<SkpWriteException>(() => b.AddScene("S", (0, -100, 50), (0, 0, 0), fov: 180.0));
            Assert.Throws<SkpWriteException>(() => b.AddScene("S", (0, -100, 50), (0, 0, 0), orthoHeight: 0.0));
            Assert.Throws<SkpWriteException>(() => b.AddScene("S", (0, -100, 50), (0, 0, 0), hiddenLayers: new[] { 9999 }));
            Assert.Throws<SkpWriteException>(() => b.AddScene("S", (0, -100, 50), (0, 0, 0), hiddenLayers: new[] { 0 }));
            Assert.Throws<SkpWriteException>(() => mBuilder.AddScene("BadMat", (0, -100, 50), (0, 0, 0), hiddenLayers: new[] { red }));

            b.AddScene("Dup", (0, -100, 50), (0, 0, 0));
            Assert.Throws<SkpWriteException>(() => b.AddScene("Dup", (0, -200, 50), (0, 0, 0)));
        }
    }
}
