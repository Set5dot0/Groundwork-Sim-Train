using System;
using QuarryRailway;

internal static class TestRailwaySound
{
    static void Check(bool condition, string message)
    {
        if (!condition) throw new Exception(message);
    }

    static double Energy(short[] clip, int channel)
    {
        double energy = 0;
        for (int i = channel; i < clip.Length; i += 2)
            energy += (double)clip[i] * clip[i];
        return energy;
    }

    static short[] Output(SteamMixer mixer)
    {
        short[] result = new short[9600];
        mixer.Mix(result);
        return result;
    }

    static Snapshot State(float listenX, uint phase, float speed)
    {
        return new Snapshot { Flags = 7, ListenerX = listenX, RightX = 1,
                              Phase = phase, Speed = speed, Timestamp = 1 };
    }

    static void VerifyPacket()
    {
        byte[] packet = new byte[64];
        BitConverter.GetBytes(12U).CopyTo(packet, 0);
        BitConverter.GetBytes(Snapshot.Magic).CopyTo(packet, 4);
        BitConverter.GetBytes(1U).CopyTo(packet, 8);
        BitConverter.GetBytes(7U).CopyTo(packet, 12);
        BitConverter.GetBytes(1100000UL).CopyTo(packet, 16);
        BitConverter.GetBytes(266000000U).CopyTo(packet, 24);
        BitConverter.GetBytes(-3.25f).CopyTo(packet, 28);
        BitConverter.GetBytes(-43.1f).CopyTo(packet, 32);
        BitConverter.GetBytes(5.3f).CopyTo(packet, 36);
        BitConverter.GetBytes(21.0f).CopyTo(packet, 40);
        BitConverter.GetBytes(-44.2f).CopyTo(packet, 44);
        BitConverter.GetBytes(4.1f).CopyTo(packet, 48);
        BitConverter.GetBytes(24.1f).CopyTo(packet, 52);
        BitConverter.GetBytes(.75f).CopyTo(packet, 56);
        BitConverter.GetBytes(.66f).CopyTo(packet, 60);

        Snapshot received;
        Check(Snapshot.TryDecode(packet, 12, out received), "rejects coherent packet");
        Check(received.Phase == 266000000 && received.Flags == 7 &&
              received.Speed == -3.25f && received.ListenerZ == 24.1f &&
              received.EngineX == -43.1f && received.EngineY == 5.3f &&
              received.RightX == .75f && received.RightZ == .66f, "decodes a telemetry field incorrectly");
        Check(!Snapshot.TryDecode(packet, 14, out received) &&
              !Snapshot.TryDecode(packet, 13, out received), "accepts concurrent write");
        BitConverter.GetBytes(uint.MaxValue).CopyTo(packet, 24);
        Check(!Snapshot.TryDecode(packet, 12, out received), "accepts an impossible freight phase");
        BitConverter.GetBytes(23U).CopyTo(packet, 12);
        Check(Snapshot.TryDecode(packet, 12, out received), "rejects a valid large loop odometer");
        BitConverter.GetBytes(float.NaN).CopyTo(packet, 28);
        Check(!Snapshot.TryDecode(packet, 12, out received), "accepts invalid speed");

        BitConverter.GetBytes(-3.25f).CopyTo(packet, 28);
        BitConverter.GetBytes(2U).CopyTo(packet, 8);
        Check(!Snapshot.TryDecode(packet, 12, out received), "accepts truncated v2 telemetry");
        Array.Resize(ref packet, Snapshot.PacketSize);
        BitConverter.GetBytes(55U).CopyTo(packet, 12);
        BitConverter.GetBytes(uint.MaxValue).CopyTo(packet, 64);
        Check(Snapshot.TryDecode(packet, 12, out received) && received.HasChuffSync &&
              received.ChuffSerial == uint.MaxValue, "cannot read an authoritative chuff event");
        BitConverter.GetBytes(23U).CopyTo(packet, 12);
        Check(Snapshot.TryDecode(packet, 12, out received) && !received.HasChuffSync,
              "enables native chuffs on a legacy route");
    }

    public static void Main(string[] args)
    {
        VerifyPacket();
        string assets = args[0];
        SteamMixer left = new SteamMixer(assets, 1);
        left.SetState(State(18, 1000000, 0), true, false);
        short[] leftOutput = Output(left);
        Check(Energy(leftOutput, 0) > Energy(leftOutput, 1) * 2, "source does not pan left");

        SteamMixer right = new SteamMixer(assets, 1);
        right.SetState(State(-18, 1000000, 0), true, false);
        short[] rightOutput = Output(right);
        Check(Energy(rightOutput, 1) > Energy(rightOutput, 0) * 2, "source does not pan right");

        SteamMixer far = new SteamMixer(assets, 1);
        far.SetState(State(-75, 1000000, 0), true, false);
        Check(Energy(Output(far), 1) * 15 < Energy(rightOutput, 1), "distant source remains loud");

        SteamMixer idle = new SteamMixer(assets, 1);
        idle.SetState(State(1, 1000000, 0), true, false);
        short[] idleOutput = Output(idle);
        Check(Energy(idleOutput, 0) > 0, "idle source is silent");

        SteamMixer forward = new SteamMixer(assets, 1);
        forward.SetState(State(1, 1000000, 4), true, false);
        forward.SetState(State(1, 3000000, 4), true, false);
        short[] moveOutput = Output(forward);

        SteamMixer reverse = new SteamMixer(assets, 1);
        reverse.SetState(State(1, 3000000, -4), true, false);
        reverse.SetState(State(1, 1000000, -4), true, false);
        short[] reverseOutput = Output(reverse);
        Check(Energy(moveOutput, 0) > Energy(idleOutput, 0) * 2, "motion did not trigger chuff");
        for (int i = 0; i < moveOutput.Length; ++i)
            Check(moveOutput[i] == reverseOutput[i], "reverse direction changes exhaust cadence");

        SteamMixer loop = new SteamMixer(assets, 1);
        Snapshot loopBefore = State(1, uint.MaxValue - 599999, -4);
        loopBefore.Flags |= 16;
        Snapshot loopAfter = State(1, 0, -4);
        loopAfter.Flags |= 16;
        loop.SetState(loopBefore, true, false);
        loop.SetState(loopAfter, true, false);
        short[] rolloverOutput = Output(loop);
        for (int i = 0; i < moveOutput.Length; ++i)
            Check(moveOutput[i] == rolloverOutput[i], "loop odometer rollover changes exhaust cadence");

        Snapshot syncedBefore = State(1, 1000000, -4);
        syncedBefore.Flags |= 16 | 32;
        syncedBefore.HasChuffSync = true;
        syncedBefore.ChuffSerial = uint.MaxValue;
        Snapshot syncedAfter = syncedBefore;
        syncedAfter.Phase += 600000;
        SteamMixer quiet = new SteamMixer(assets, 1);
        quiet.SetState(syncedBefore, true, false);
        quiet.SetState(syncedAfter, true, false);
        double noEvent = Energy(Output(quiet), 0);
        SteamMixer timed = new SteamMixer(assets, 1);
        timed.SetState(syncedBefore, true, false);
        syncedAfter.ChuffSerial = 0;
        timed.SetState(syncedAfter, true, false);
        Check(Energy(Output(timed), 0) > noEvent * 2,
              "audio did not follow the native chuff event through rollover");
        timed.SetState(syncedAfter, true, false);
        for (int i = 0; i < 12; ++i)
        {
            Output(timed);
            Output(quiet);
        }
        short[] settled = Output(timed), baseline = Output(quiet);
        for (int i = 0; i < settled.Length; ++i)
            Check(settled[i] == baseline[i], "unchanged native chuff serial causes repeated playback");

        SteamMixer whistle = new SteamMixer(assets, 1);
        whistle.SetState(State(1, 1000000, 0), true, true);
        Check(Energy(Output(whistle), 0) > Energy(idleOutput, 0) * 2, "whistle did not play");

        forward.SetState(State(1, 3000000, 4), false, false);
        Output(forward);
        Check(Energy(Output(forward), 0) == 0, "stale or inactive telemetry fails to mute");

        Console.WriteLine("PASS: packet compatibility, stereo, reversible distance and synchronized exhaust, whistle and inactivity fade.");
    }
}
