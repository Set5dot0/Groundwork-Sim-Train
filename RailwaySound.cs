using System;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Threading;

namespace QuarryRailway
{
    internal static class Native
    {
        [DllImport("kernel32.dll", SetLastError = true)]
        internal static extern IntPtr OpenProcess(uint access, bool inheritHandle, int processId);
        [DllImport("kernel32.dll", SetLastError = true)]
        internal static extern bool ReadProcessMemory(IntPtr process, IntPtr address, [Out] byte[] buffer,
                                                       UIntPtr size, out UIntPtr read);
        [DllImport("kernel32.dll")]
        internal static extern uint WaitForSingleObject(IntPtr handle, uint milliseconds);
        [DllImport("kernel32.dll")]
        internal static extern bool CloseHandle(IntPtr handle);
        [DllImport("user32.dll")]
        internal static extern IntPtr GetForegroundWindow();
        [DllImport("user32.dll")]
        internal static extern uint GetWindowThreadProcessId(IntPtr window, out uint processId);
        [DllImport("user32.dll")]
        internal static extern short GetAsyncKeyState(int virtualKey);
        [DllImport("winmm.dll")]
        internal static extern uint waveOutOpen(out IntPtr handle, uint deviceId, ref WaveFormat format,
                                               IntPtr callback, IntPtr instance, uint flags);
        [DllImport("winmm.dll")]
        internal static extern uint waveOutPrepareHeader(IntPtr handle, IntPtr header, uint size);
        [DllImport("winmm.dll")]
        internal static extern uint waveOutUnprepareHeader(IntPtr handle, IntPtr header, uint size);
        [DllImport("winmm.dll")]
        internal static extern uint waveOutWrite(IntPtr handle, IntPtr header, uint size);
        [DllImport("winmm.dll")]
        internal static extern uint waveOutReset(IntPtr handle);
        [DllImport("winmm.dll")]
        internal static extern uint waveOutClose(IntPtr handle);
    }

    [StructLayout(LayoutKind.Sequential, Pack = 2)]
    internal struct WaveFormat
    {
        internal ushort Tag, Channels;
        internal uint SamplesPerSecond, AverageBytesPerSecond;
        internal ushort BlockAlign, BitsPerSample, ExtraSize;
    }

    [StructLayout(LayoutKind.Sequential)]
    internal struct WaveHeader
    {
        internal IntPtr Data;
        internal uint BufferLength, BytesRecorded;
        internal IntPtr User;
        internal uint Flags, Loops;
        internal IntPtr Next, Reserved;
    }

    internal sealed class WaveOutput : IDisposable
    {
        const int FrameCount = 512;
        static readonly uint HeaderSize = (uint)Marshal.SizeOf(typeof(WaveHeader));
        static readonly int FlagsOffset = Marshal.OffsetOf(typeof(WaveHeader), "Flags").ToInt32();
        readonly short[] stereo = new short[FrameCount * 2];
        readonly Buffer[] queue = new Buffer[4];
        IntPtr handle;

        sealed class Buffer
        {
            internal IntPtr Header, Samples;
            internal bool Prepared, Written;
        }

        internal WaveOutput()
        {
            WaveFormat format = new WaveFormat();
            format.Tag = 1;
            format.Channels = 2;
            format.SamplesPerSecond = 48000;
            format.BlockAlign = 4;
            format.BitsPerSample = 16;
            format.AverageBytesPerSecond = format.SamplesPerSecond * format.BlockAlign;
            try
            {
                Require(Native.waveOutOpen(out handle, uint.MaxValue, ref format,
                                           IntPtr.Zero, IntPtr.Zero, 0), "open the playback device");
                for (int i = 0; i < queue.Length; ++i)
                {
                    Buffer buffer = new Buffer();
                    queue[i] = buffer;
                    buffer.Samples = Marshal.AllocHGlobal(FrameCount * 4);
                    buffer.Header = Marshal.AllocHGlobal((int)HeaderSize);
                    WaveHeader header = new WaveHeader();
                    header.Data = buffer.Samples;
                    header.BufferLength = FrameCount * 4;
                    Marshal.StructureToPtr(header, buffer.Header, false);
                    Require(Native.waveOutPrepareHeader(handle, buffer.Header, HeaderSize),
                            "prepare a playback buffer");
                    buffer.Prepared = true;
                }
            }
            catch
            {
                Dispose();
                throw;
            }
        }

        // Requeue ready buffers in queue order, including after app delays
        // that leave more than one buffer complete at once.
        int next;

        internal void Pump(SteamMixer mixer)
        {
            for (int i = 0; i < queue.Length; ++i)
            {
                Buffer buffer = queue[next];
                if (buffer.Written && (Marshal.ReadInt32(buffer.Header, FlagsOffset) & 1) == 0)
                    return;
                mixer.Mix(stereo);
                Marshal.Copy(stereo, 0, buffer.Samples, stereo.Length);
                Require(Native.waveOutWrite(handle, buffer.Header, HeaderSize), "queue train audio");
                buffer.Written = true;
                next = (next + 1) % queue.Length;
            }
        }

        static void Require(uint status, string action)
        {
            if (status != 0)
                throw new InvalidOperationException("Couldn't " + action + " (Windows audio error " +
                                                    status.ToString(CultureInfo.InvariantCulture) + ").");
        }

        public void Dispose()
        {
            if (handle == IntPtr.Zero)
                return;
            Native.waveOutReset(handle);
            foreach (Buffer buffer in queue)
            {
                if (buffer == null)
                    continue;
                // Retain any memory Windows still owns if the device failed.
                if (buffer.Prepared && Native.waveOutUnprepareHeader(handle, buffer.Header, HeaderSize) != 0)
                    continue;
                if (buffer.Header != IntPtr.Zero)
                    Marshal.FreeHGlobal(buffer.Header);
                if (buffer.Samples != IntPtr.Zero)
                    Marshal.FreeHGlobal(buffer.Samples);
            }
            Native.waveOutClose(handle);
            handle = IntPtr.Zero;
        }
    }

    internal struct Snapshot
    {
        internal const uint Magic = 0x31534e54, LastPhase = 320000000;
        internal const int PacketSize = 72;
        internal uint Flags, Phase, ChuffSerial;
        internal bool HasChuffSync;
        internal float Speed, EngineX, EngineY, EngineZ, ListenerX, ListenerY, ListenerZ, RightX, RightZ;
        internal ulong Timestamp;

        internal static bool TryDecode(byte[] data, uint sequence, out Snapshot output)
        {
            output = new Snapshot();
            if (data.Length < 64 || (sequence & 1) != 0 || BitConverter.ToUInt32(data, 0) != sequence ||
                BitConverter.ToUInt32(data, 4) != Magic)
                return false;
            uint version = BitConverter.ToUInt32(data, 8);
            if (version != 1 && (version != 2 || data.Length < PacketSize))
                return false;
            output.Flags = BitConverter.ToUInt32(data, 12);
            output.HasChuffSync = version == 2 && (output.Flags & 32) != 0;
            if (output.HasChuffSync)
                output.ChuffSerial = BitConverter.ToUInt32(data, 64);
            output.Timestamp = BitConverter.ToUInt64(data, 16);
            output.Phase = BitConverter.ToUInt32(data, 24);
            output.Speed = BitConverter.ToSingle(data, 28);
            output.EngineX = BitConverter.ToSingle(data, 32);
            output.EngineY = BitConverter.ToSingle(data, 36);
            output.EngineZ = BitConverter.ToSingle(data, 40);
            output.ListenerX = BitConverter.ToSingle(data, 44);
            output.ListenerY = BitConverter.ToSingle(data, 48);
            output.ListenerZ = BitConverter.ToSingle(data, 52);
            output.RightX = BitConverter.ToSingle(data, 56);
            output.RightZ = BitConverter.ToSingle(data, 60);
            return ((output.Flags & 16) != 0 || output.Phase <= LastPhase) &&
                   Math.Abs(output.Speed) <= 20 && output.Timestamp != 0 &&
                   Math.Abs(output.EngineX) < 1000000 && Math.Abs(output.EngineY) < 1000000 &&
                   Math.Abs(output.EngineZ) < 1000000 && Math.Abs(output.ListenerX) < 1000000 &&
                   Math.Abs(output.ListenerY) < 1000000 && Math.Abs(output.ListenerZ) < 1000000 &&
                   Math.Abs(output.RightX) <= 1.01 && Math.Abs(output.RightZ) <= 1.01;
        }
    }

    internal sealed class GameLink : IDisposable
    {
        const uint ReadAndWaitAccess = 0x10 | 0x1000 | 0x100000;
        readonly byte[] packet = new byte[Snapshot.PacketSize];
        readonly byte[] currentSequence = new byte[4];
        readonly int processId;
        readonly IntPtr baseAddress;
        IntPtr process;

        GameLink(int id, IntPtr handle, IntPtr address)
        {
            processId = id;
            process = handle;
            baseAddress = address;
        }

        internal static GameLink Find(string expectedHash, uint packetRva, int waitSeconds,
                                      Func<bool> stopRequested)
        {
            Stopwatch timer = Stopwatch.StartNew();
            int lastCheckedPid = 0;
            string lastCheckedPath = null;
            do
            {
                Process[] candidates = Process.GetProcessesByName("game");
                try
                {
                    foreach (Process candidate in candidates)
                    {
                        try
                        {
                            ProcessModule module = candidate.MainModule;
                            if (module == null || packetRva + Snapshot.PacketSize > module.ModuleMemorySize)
                                continue;
                            string path = module.FileName;
                            if (candidate.Id == lastCheckedPid && path == lastCheckedPath)
                                continue;
                            string digest;
                            using (SHA256 sha = SHA256.Create())
                            using (FileStream data = File.Open(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite))
                                digest = BitConverter.ToString(sha.ComputeHash(data)).Replace("-", String.Empty);
                            lastCheckedPid = candidate.Id;
                            lastCheckedPath = path;
                            if (!String.Equals(expectedHash, digest, StringComparison.OrdinalIgnoreCase))
                                continue;
                            IntPtr handle = Native.OpenProcess(ReadAndWaitAccess, false, candidate.Id);
                            if (handle != IntPtr.Zero)
                                return new GameLink(candidate.Id, handle, IntPtr.Add(module.BaseAddress, (int)packetRva));
                            lastCheckedPid = 0;
                        }
                        catch (System.ComponentModel.Win32Exception) { }
                        catch (InvalidOperationException) { }
                        catch (IOException) { }
                        catch (UnauthorizedAccessException) { }
                    }
                }
                finally
                {
                    foreach (Process candidate in candidates)
                        candidate.Dispose();
                }
                if (stopRequested())
                    return null;
                Thread.Sleep(350);
            }
            while (timer.Elapsed.TotalSeconds < waitSeconds);
            return null;
        }

        internal bool Running
        {
            get { return Native.WaitForSingleObject(process, 0) == 0x102; }
        }

        internal bool Foreground
        {
            get
            {
                uint owner;
                IntPtr window = Native.GetForegroundWindow();
                return window != IntPtr.Zero && Native.GetWindowThreadProcessId(window, out owner) != 0 &&
                       owner == (uint)processId;
            }
        }

        bool Read(byte[] data)
        {
            UIntPtr size = new UIntPtr((uint)data.Length);
            UIntPtr read;
            return Native.ReadProcessMemory(process, baseAddress, data, size, out read) && read == size;
        }

        internal bool Sample(out Snapshot snapshot)
        {
            snapshot = new Snapshot();
            for (int retry = 0; retry < 3; ++retry)
                if (Read(packet) && Read(currentSequence) &&
                    Snapshot.TryDecode(packet, BitConverter.ToUInt32(currentSequence, 0), out snapshot))
                    return true;
            return false;
        }

        public void Dispose()
        {
            if (process != IntPtr.Zero)
                Native.CloseHandle(process);
            process = IntPtr.Zero;
        }
    }

    internal static class Clip
    {
        internal static float[] Read(string assets, string name)
        {
            string path = Path.Combine(assets, name + ".wav");
            using (BinaryReader source = new BinaryReader(File.OpenRead(path)))
            {
                if (source.ReadUInt32() != 0x46464952)
                    throw new InvalidDataException(name + " must be a PCM WAV file.");
                source.ReadUInt32();
                if (source.ReadUInt32() != 0x45564157)
                    throw new InvalidDataException(name + " must be a PCM WAV file.");
                bool validFormat = false;
                while (source.BaseStream.Length - source.BaseStream.Position >= 8)
                {
                    uint type = source.ReadUInt32(), size = source.ReadUInt32();
                    long next = source.BaseStream.Position + size + (size & 1);
                    if (next > source.BaseStream.Length)
                        break;
                    if (type == 0x20746d66 && size >= 16)
                    {
                        ushort format = source.ReadUInt16(), channels = source.ReadUInt16();
                        uint rate = source.ReadUInt32();
                        source.ReadUInt32();
                        ushort block = source.ReadUInt16(), bits = source.ReadUInt16();
                        validFormat = format == 1 && channels == 1 && rate == 48000 && bits == 16 && block == 2;
                    }
                    else if (type == 0x61746164 && validFormat && size >= 4 && size <= 5760000 && (size & 1) == 0)
                    {
                        float[] samples = new float[size / 2];
                        for (int i = 0; i < samples.Length; ++i)
                            samples[i] = source.ReadInt16() / 32768f;
                        return samples;
                    }
                    source.BaseStream.Position = next;
                }
                throw new InvalidDataException(name + " must contain 48 kHz mono 16-bit PCM.");
            }
        }
    }

    internal sealed class SteamMixer
    {
        const float ChuffSpacing = (float)(Math.PI * 1.46 / 4.0), ClackSpacing = 1.6f;
        const float PhaseToDistance = 3.0f / 10000000.0f;
        const double Smooth = .0025;
        readonly float[] idle, rolling, chuff, clack, whistle, brake;
        readonly Voice[] voices = new Voice[12];
        readonly double master;
        double idleIndex, rollingIndex, chuffDistance, clackDistance;
        double left, right, wantedLeft, wantedRight, speed, wantedSpeed;
        uint lastPhase, lastChuffSerial;
        bool havePhase, lastWhistle, lastBrake, lastLoop, lastChuffSync;
        int voiceIndex, beat;

        struct Voice
        {
            internal float[] Clip;
            internal double Index, Rate, Level;
        }

        internal SteamMixer(string path, double volume)
        {
            idle = Clip.Read(path, "steam_idle");
            rolling = Clip.Read(path, "rolling_loop");
            chuff = Clip.Read(path, "exhaust_chuff");
            clack = Clip.Read(path, "rail_clack");
            whistle = Clip.Read(path, "whistle");
            brake = Clip.Read(path, "brake");
            master = volume;
        }

        internal void SetState(Snapshot state, bool active, bool whistleDown)
        {
            if (!active)
            {
                wantedLeft = wantedRight = wantedSpeed = 0;
                havePhase = false;
                lastWhistle = true;
                lastBrake = false;
                return;
            }

            double dx = state.EngineX - state.ListenerX;
            double dy = state.EngineY - state.ListenerY;
            double dz = state.EngineZ - state.ListenerZ;
            double distance = Math.Sqrt(dx * dx + dy * dy + dz * dz);
            double far = Math.Max(0, 1 - Math.Max(0, distance - 62) / 53);
            double attenuation = far / (1 + Math.Pow(distance / 11, 1.65));
            double horizontal = Math.Sqrt(dx * dx + dz * dz);
            double stereo = horizontal > .001 ? (dx * state.RightX + dz * state.RightZ) / horizontal : 0;
            stereo *= Math.Min(1, distance / 5) * .80;
            stereo = Math.Max(-.85, Math.Min(.85, stereo));
            double balance = (stereo + 1) * Math.PI / 4;
            wantedLeft = Math.Cos(balance) * attenuation * master;
            wantedRight = Math.Sin(balance) * attenuation * master;
            wantedSpeed = Math.Abs(state.Speed);

            bool loop = (state.Flags & 16) != 0;
            if (havePhase && lastLoop == loop)
            {
                // A loop frame carries cumulative wheel travel in micrometres,
                // so unsigned subtraction also handles an odometer rollover.
                double distanceStep = loop ? unchecked(state.Phase - lastPhase) / 1000000.0
                    : Math.Abs((double)state.Phase - lastPhase) * PhaseToDistance;
                if (distanceStep <= 3.5)
                {
                    clackDistance += distanceStep;
                    if (state.HasChuffSync)
                    {
                        uint events = unchecked(state.ChuffSerial - lastChuffSerial);
                        if (lastChuffSync && events > 0 && events <= 16 && wantedSpeed >= .055)
                            PlayChuff();
                        chuffDistance = 0;
                    }
                    else
                    {
                        chuffDistance += distanceStep;
                        if (chuffDistance >= ChuffSpacing && wantedSpeed >= .055)
                        {
                            chuffDistance %= ChuffSpacing;
                            PlayChuff();
                        }
                    }
                    if (clackDistance >= ClackSpacing && wantedSpeed >= .08)
                    {
                        clackDistance %= ClackSpacing;
                        Play(clack, .11 + Math.Min(wantedSpeed, 8) * .018, .95 + (beat & 1) * .08);
                    }
                }
                else
                {
                    chuffDistance = clackDistance = 0;
                }
            }
            else
            {
                chuffDistance = .75 * ChuffSpacing;
                clackDistance = .4 * ClackSpacing;
            }
            lastPhase = state.Phase;
            lastLoop = loop;
            lastChuffSerial = state.ChuffSerial;
            lastChuffSync = state.HasChuffSync;
            havePhase = true;
            bool braking = (state.Flags & 8) != 0;
            if (braking && !lastBrake && wantedSpeed > .6)
                Play(brake, .32, 1);
            lastBrake = braking;

            if (whistleDown && !lastWhistle)
                Play(whistle, .68, 1);
            lastWhistle = whistleDown;
        }

        void PlayChuff()
        {
            ++beat;
            Play(chuff, .42 + Math.Min(wantedSpeed, 6) * .055,
                 .91 + (beat & 3) * .055 + wantedSpeed * .025);
        }

        void Play(float[] clip, double level, double rate)
        {
            voices[voiceIndex++] = new Voice { Clip = clip, Index = 0, Level = level, Rate = rate };
            if (voiceIndex == voices.Length)
                voiceIndex = 0;
        }

        static float Loop(float[] clip, ref double index, double rate)
        {
            int offset = (int)index;
            int following = offset + 1 < clip.Length ? offset + 1 : 0;
            float sample = (float)(clip[offset] + (clip[following] - clip[offset]) * (index - offset));
            index += rate;
            if (index >= clip.Length)
                index -= clip.Length;
            return sample;
        }

        static short Limit(double sample)
        {
            return (short)(Math.Max(-.96, Math.Min(.96, sample)) * 32767);
        }

        internal void Mix(short[] stereo)
        {
            for (int frame = 0; frame < stereo.Length; frame += 2)
            {
                left += (wantedLeft - left) * Smooth;
                right += (wantedRight - right) * Smooth;
                speed += (wantedSpeed - speed) * Smooth;
                double moving = Math.Min(1, speed / 4.2);
                double sample = Loop(idle, ref idleIndex, 1) * (.25 - .07 * moving) +
                    Loop(rolling, ref rollingIndex, .54 + moving * .60) * moving * .27;
                for (int i = 0; i < voices.Length; ++i)
                {
                    Voice voice = voices[i];
                    if (voice.Clip == null)
                        continue;
                    int offset = (int)voice.Index;
                    if (offset + 1 >= voice.Clip.Length)
                    {
                        voices[i].Clip = null;
                        continue;
                    }
                    sample += (voice.Clip[offset] + (voice.Clip[offset + 1] - voice.Clip[offset]) *
                               (voice.Index - offset)) * voice.Level;
                    voices[i].Index += voice.Rate;
                }
                stereo[frame] = Limit(sample * left);
                stereo[frame + 1] = Limit(sample * right);
            }
        }
    }

    public static class RailwaySound
    {
        static volatile bool stop;

        public static void Run(string hash, uint rva, string assets, double volume, int whistleVirtualKey)
        {
            if (!Environment.Is64BitProcess)
                throw new InvalidOperationException("Run Railway Sound in 64-bit Windows PowerShell.");
            if (rva == 0 || rva > 0x7FFF0000 || String.IsNullOrEmpty(hash) || hash.Length != 64 ||
                !(volume >= 0 && volume <= 1))
                throw new ArgumentException("RailwaySound.json contains an invalid game hash, RVA, or volume.");
            using (Mutex singleton = new Mutex(false, @"Local\QuarryNo17RailwaySound"))
            {
                bool locked;
                try { locked = singleton.WaitOne(0); }
                catch (AbandonedMutexException) { locked = true; }
                if (!locked)
                {
                    Console.WriteLine("Railway Sound is already running.");
                    return;
                }
                try { RunAttached(hash, rva, assets, volume, whistleVirtualKey); }
                finally { singleton.ReleaseMutex(); }
            }
        }

        static void RunAttached(string hash, uint rva, string assets, double volume, int whistleVirtualKey)
        {
            stop = false;
            ConsoleCancelEventHandler cancel = delegate(object sender, ConsoleCancelEventArgs args)
            {
                args.Cancel = true;
                stop = true;
            };
            Console.CancelKeyPress += cancel;
            try
            {
                Console.WriteLine("Railway Sound is waiting for the supported installed copy of Groundwork.");
                using (GameLink game = GameLink.Find(hash, rva, 180, delegate { return stop; }))
                {
                    if (game == null)
                    {
                        if (!stop)
                            throw new InvalidOperationException("The supported patched Groundwork process did not start.");
                        return;
                    }
                    SteamMixer mixer = new SteamMixer(assets, volume);
                    using (WaveOutput output = new WaveOutput())
                    {
                        Console.WriteLine("Railway Sound attached. In the cab, press {0} to sound the whistle.",
                                          (char)whistleVirtualKey);
                        Stopwatch timer = Stopwatch.StartNew();
                        long refreshed = -1000;
                        ulong lastTimestamp = 0;
                        Snapshot current = new Snapshot();
                        while (!stop && game.Running)
                        {
                            Snapshot read;
                            if (game.Sample(out read))
                            {
                                current = read;
                                if (current.Timestamp != lastTimestamp)
                                {
                                    lastTimestamp = current.Timestamp;
                                    refreshed = timer.ElapsedMilliseconds;
                                }
                            }
                            bool active = timer.ElapsedMilliseconds - refreshed <= 375 &&
                                          (current.Flags & 5) == 5 && game.Foreground;
                            bool whistle = active && (current.Flags & 2) != 0 &&
                                           Native.GetAsyncKeyState(whistleVirtualKey) < 0;
                            mixer.SetState(current, active, whistle);
                            output.Pump(mixer);
                            Thread.Sleep(4);
                        }
                    }
                }
            }
            finally
            {
                Console.CancelKeyPress -= cancel;
            }
        }
    }
}
