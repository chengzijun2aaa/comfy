using System;
using System.IO;
using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;

partial class Studio {
    const string Releases="https://github.com/chengzijun2aaa/comfy/releases/";
    static string Hash(string path) {
        using(var sha=SHA256.Create())
        using(var file=File.OpenRead(path))return BitConverter.ToString(sha.ComputeHash(file)).Replace("-","");
    }
    static string[] Verify(string body) {
        var fields=body.Trim().Split('|');
        if(fields.Length!=3||!Regex.IsMatch(fields[0],@"^\d+\.\d+\.\d+$")||!Regex.IsMatch(fields[1],"^[0-9A-F]{64}$"))
            throw new Exception("更新清单格式无效");
        using(var rsa=new RSACryptoServiceProvider()){
            rsa.PersistKeyInCsp=false;
            rsa.FromXmlString(Build.PublicKey);
            if(!rsa.VerifyData(Encoding.UTF8.GetBytes(fields[0]+"|"+fields[1]),"SHA256",Convert.FromBase64String(fields[2])))
                throw new Exception("更新签名无效");
        }
        return fields;
    }
    static void Download(string url,Stream output,long max,int timeout) {
        var req=(HttpWebRequest)WebRequest.Create(url);
        req.UserAgent="AIRetouchStudio/"+Build.Version;
        req.Timeout=req.ReadWriteTimeout=timeout;
        using(var response=req.GetResponse())
        using(var input=response.GetResponseStream()){
            if(response.ResponseUri.Scheme!="https")throw new Exception("下载地址无效");
            byte[] b=new byte[65536];int n;
            while((n=input.Read(b,0,b.Length))>0){
                max-=n;if(max<0)throw new Exception("下载超出大小限制");
                output.Write(b,0,n);
            }
        }
    }
    static string CheckUpdate() {
        string body;
        using(var ms=new MemoryStream()){
            Download(Releases+"latest/download/studio-update.txt",ms,4096,15000);
            body=Encoding.ASCII.GetString(ms.ToArray());
        }
        var fields=Verify(body);
        string v=fields[0];
        if(Version.Parse(v)<=Version.Parse(Build.Version))return "";
        Directory.CreateDirectory(P("updates"));
        string file=P("updates\\Setup-"+v+".exe");
        if(!File.Exists(file)||Hash(file)!=fields[1]){
            string tmp=file+".part";
            try{
                using(var output=File.Create(tmp))Download(Releases+"download/v"+v+"/AI-Retouch-Studio-"+v+"-Setup.exe",output,536870912,60000);
                if(Hash(tmp)!=fields[1])throw new Exception("下载文件校验失败");
                if(File.Exists(file))File.Delete(file);
                File.Move(tmp,file);
            }finally{File.Delete(tmp);}
        }
        Write("updates\\pending",body);
        return v;
    }
    static string Pending() {
        string body=Read("updates\\pending","");
        if(body=="")return null;
        var fields=Verify(body);
        string exe=P("updates\\Setup-"+fields[0]+".exe");
        if(Version.Parse(fields[0])<=Version.Parse(Build.Version))return null;
        if(!File.Exists(exe)||Hash(exe)!=fields[1])throw new Exception("安装包摘要不匹配");
        return exe;
    }
}
