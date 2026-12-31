using System;
using System.IO;

partial class Studio {
    static int TestUpdate() {
        string body = File.ReadAllText(@"dist\studio-update.txt");
        var fields = Verify(body);
        string file = @"dist\AI-Retouch-Studio-" + fields[0] + "-Setup.exe";
        if (fields[0] != Build.Version || fields[1] != Hash(file)) return 1;
        try { Verify("99.0.0" + body.Substring(body.IndexOf('|'))); return 2; }
        catch (Exception) { }
        Console.WriteLine("Release signature, digest and tamper checks OK");
        return 0;
    }
    public class Tests {
        public static int Main() { return TestUpdate(); }
    }
}
